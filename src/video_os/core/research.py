"""Live public research and independently sourced niche assessments."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Literal, Protocol
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select

from video_os.db import NicheRow, ResearchObservationRow


class ResearchError(Exception):
    pass


class SearchRequest(BaseModel):
    topic: str = Field(min_length=2, max_length=160)
    region: str = Field(default="US", pattern=r"^[A-Z]{2}$")
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,8})?$")
    days: int = Field(default=90, ge=7, le=365)
    limit: int = Field(default=25, ge=5, le=50)
    category: str | None = Field(default=None, pattern=r"^[0-9]{1,4}$")
    duration: Literal["any", "short", "medium", "long"] = "any"
    order: Literal["relevance", "date", "viewCount"] = "relevance"


class ResearchProvider(Protocol):
    def search(self, query: SearchRequest) -> dict: ...
    def competitor(self, channel_id: str) -> dict: ...


class YouTubeResearch:
    """Read only public metadata. Live API responses are returned without storage."""

    def __init__(self, key: str, transport: httpx.BaseTransport | None = None):
        self.key = key
        self.transport = transport

    def _get(self, resource: str, **params) -> list[dict]:
        try:
            with httpx.Client(
                base_url="https://www.googleapis.com/youtube/v3/",
                timeout=12, transport=self.transport, trust_env=False,
            ) as client:
                response = client.get(resource, params={**params, "key": self.key})
                if response.status_code in {403, 429}:
                    raise ResearchError("YouTube denied the request. Check API access, key restrictions and quota.")
                response.raise_for_status()
                return response.json()["items"]
        except (httpx.HTTPError, ValueError, KeyError):
            raise ResearchError("YouTube did not return a usable response.") from None

    @staticmethod
    def _video(item: dict) -> dict:
        snippet = item["snippet"]
        stats = item.get("statistics", {})
        return {
            "id": item["id"], "url": f"https://www.youtube.com/watch?v={item['id']}",
            "title": snippet["title"], "channel_id": snippet["channelId"],
            "channel": snippet["channelTitle"], "published_at": snippet["publishedAt"],
            "duration": item["contentDetails"]["duration"], "category": snippet.get("categoryId"),
            "language": snippet.get("defaultAudioLanguage"),
            "thumbnail": snippet.get("thumbnails", {}).get("medium", {}).get("url"),
            **{name: int(stats[key]) if key in stats else None for name, key in
               (("views", "viewCount"), ("likes", "likeCount"), ("comments", "commentCount"))},
        }

    @staticmethod
    def _channel(item: dict) -> dict:
        snippet, stats = item["snippet"], item.get("statistics", {})
        return {
            "id": item["id"], "url": f"https://www.youtube.com/channel/{item['id']}",
            "title": snippet["title"], "country": snippet.get("country"),
            "subscribers": int(stats["subscriberCount"]) if "subscriberCount" in stats
            and not stats.get("hiddenSubscriberCount") else None,
            "views": int(stats["viewCount"]) if "viewCount" in stats else None,
            "public_videos": int(stats["videoCount"]) if "videoCount" in stats else None,
        }

    def _videos(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        items = self._get("videos", part="snippet,statistics,contentDetails", id=",".join(dict.fromkeys(ids)))
        by_id = {item["id"]: self._video(item) for item in items}
        return [by_id[key] for key in dict.fromkeys(ids) if key in by_id]

    def search(self, query: SearchRequest) -> dict:
        start = datetime.now(timezone.utc) - timedelta(days=query.days)
        category = {"videoCategoryId": query.category} if query.category is not None else {}
        hits = self._get(
            "search", part="snippet", q=query.topic, type="video", order=query.order,
            maxResults=query.limit, regionCode=query.region, relevanceLanguage=query.language,
            publishedAfter=start.isoformat(timespec="seconds").replace("+00:00", "Z"),
            videoDuration=query.duration, **category,
        )
        videos = self._videos([hit["id"]["videoId"] for hit in hits])
        channel_ids = list(dict.fromkeys(video["channel_id"] for video in videos))
        channels = self._get("channels", part="snippet,statistics", id=",".join(channel_ids)) if channel_ids else []
        return {
            "source": "YouTube", "basis": "observed", "observed_at": datetime.now(timezone.utc),
            "query": query.model_dump(), "videos": videos, "channels": [self._channel(c) for c in channels],
            "limits": [
                "The results are a search sample. Region controls availability and language controls relevance.",
                "Duration filters group video lengths. Shorts classification and viewer geography are unavailable.",
                "Channel growth, retention and earnings require separate evidence.",
            ],
        }

    def competitor(self, channel_id: str) -> dict:
        items = self._get("channels", part="snippet,statistics,contentDetails", id=channel_id)
        if not items:
            raise ResearchError("YouTube channel was not found.")
        channel = items[0]
        playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
        uploads = self._get("playlistItems", part="contentDetails", playlistId=playlist, maxResults=50)
        return {
            "source": "YouTube", "basis": "observed", "observed_at": datetime.now(timezone.utc),
            "channel": self._channel(channel),
            "videos": self._videos([item["contentDetails"]["videoId"] for item in uploads]),
            "sample": "Up to 50 recent public uploads",
        }


CRITERIA = {
    "demand": 18, "momentum": 12, "competition": 10, "saturation": 8, "monetization": 10,
    "geography": 5, "language": 5, "production_cost": 8, "production_difficulty": 8,
    "repeatability": 8, "differentiation": 8,
}


class Assessment(BaseModel):
    rating: int = Field(ge=0, le=5)
    reason: str = Field(min_length=5, max_length=1000)
    basis: Literal["observation", "estimate", "assumption"]
    source_url: HttpUrl | None = None


class Idea(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    audience_question: str = Field(min_length=3, max_length=800)
    angle: str = Field(min_length=3, max_length=1500)
    format: Literal["long-form", "short", "series"]
    timing: Literal["evergreen", "emerging", "time-sensitive"]
    evidence: str = Field(min_length=5, max_length=1500)


class NicheAssessment(BaseModel):
    query: SearchRequest
    notes: str = Field(default="", max_length=6000)
    assessments: dict[str, Assessment] = Field(default_factory=dict, max_length=11)
    ideas: list[Idea] = Field(default_factory=list, max_length=30)
    observations: list[str] = Field(default_factory=list, max_length=20)


def score(assessments: dict[str, Assessment]) -> dict:
    unknown = set(assessments) - CRITERIA.keys()
    if unknown:
        raise ResearchError("Unknown scoring criteria: " + ", ".join(sorted(unknown)))
    coverage = sum(CRITERIA[key] for key in assessments)
    points = sum(CRITERIA[key] * assessment.rating / 5 for key, assessment in assessments.items())
    return {
        "score": round(100 * points / coverage, 1) if coverage else None,
        "coverage_percent": coverage,
        "weights": CRITERIA,
        "basis_counts": dict(Counter(a.basis for a in assessments.values())),
        "missing": [key for key in CRITERIA if key not in assessments],
        "method": "Rate opportunity from 0 to 5. Higher means more favorable, including lower cost, difficulty, competition and saturation. The weighted score uses scored criteria; coverage shows the share of weight rated.",
    }


class NicheResearch:
    def __init__(self, sessions, provider: ResearchProvider | None, vidiq=None):
        self.sessions = sessions
        self.provider = provider
        self.vidiq = vidiq

    def provider_observation(self, request) -> dict:
        if self.vidiq is None:
            raise ResearchError("Configure the vidIQ API-key secret to run provider research.")
        result = self.vidiq.query(request)
        if request.operation == "balance":
            return result
        observation_id = uuid4().hex
        with self.sessions.begin() as session:
            session.add(ResearchObservationRow(
                id=observation_id, provider="vidIQ", operation=request.operation,
                topic=request.topic or (request.channel_id or ""), payload=result,
            ))
        return {"id": observation_id, **result}

    def observations(self) -> list[dict]:
        with self.sessions() as session:
            rows = session.scalars(select(ResearchObservationRow).order_by(
                ResearchObservationRow.created_at.desc()).limit(100))
            return [{"id": row.id, "provider": row.provider, "operation": row.operation, "topic": row.topic,
                     "observed_at": row.created_at, "credits_used": row.payload.get("credits_used")} for row in rows]

    def observation(self, observation_id: str) -> dict:
        with self.sessions() as session:
            row = session.get(ResearchObservationRow, observation_id)
            if row is None:
                raise ResearchError("Research observation not found.")
            return {"id": row.id, **row.payload}

    def save(self, assessment: NicheAssessment) -> dict:
        niche_id = uuid4().hex
        payload = {**assessment.model_dump(mode="json"), "scoring": score(assessment.assessments)}
        with self.sessions.begin() as session:
            for observation_id in set(assessment.observations):
                if session.get(ResearchObservationRow, observation_id) is None:
                    raise ResearchError("An attached research observation no longer exists.")
            session.add(NicheRow(niche_id=niche_id, payload=payload))
        return {"id": niche_id, **payload}

    def list(self) -> list[dict]:
        with self.sessions() as session:
            rows = session.scalars(select(NicheRow).order_by(NicheRow.created_at.desc()).limit(200))
            return [{"id": row.niche_id, **row.payload} for row in rows]


class PublishedObservation(BaseModel):
    channel: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=350)
    published_at: datetime
    views: int = Field(ge=0)
    subscribers: int | None = Field(default=None, ge=1)
    duration_seconds: int | None = Field(default=None, ge=1)
    topic: str = Field(min_length=1, max_length=150)
    format: Literal["short", "long-form", "unknown"] = "unknown"
    url: HttpUrl | None = None


class ObservationImport(BaseModel):
    collected_at: datetime
    source: str = Field(min_length=3, max_length=250)
    licensed_for_analysis: Literal[True]
    records: list[PublishedObservation] = Field(min_length=1, max_length=400)


def analyze_observations(imported: ObservationImport) -> dict:
    """Analyze observations the user sourced independently and is authorized to process."""
    from collections import defaultdict
    from statistics import median

    def aware(value):
        if value.utcoffset() is None:
            raise ResearchError("Imported timestamps require a timezone.")
        return value

    def bucket(age):
        if age < 7:
            return "under 7 days"
        if age < 31:
            return "7–30 days"
        return "31 days and older"

    observed = aware(imported.collected_at)
    groups = defaultdict(list)
    topics = Counter()
    by_channel = defaultdict(list)
    for item in imported.records:
        age = (observed - aware(item.published_at)).total_seconds() / 86400
        if age < 0:
            raise ResearchError("A video was published after the observation date.")
        daily = item.views / max(1.0, age)
        topics[item.topic] += 1
        groups[(item.channel, item.format, bucket(age))].append((item, daily))
        by_channel[item.channel].append(item)

    videos = []
    for (_, _, age_range), pairs in groups.items():
        for i, (item, daily) in enumerate(pairs):
            peers = [other for j, (_, other) in enumerate(pairs) if i != j]
            baseline = median(peers) if len(peers) >= 3 else None
            videos.append({
                **item.model_dump(mode="json"), "age_band": age_range,
                "view_subscriber_ratio": round(item.views / item.subscribers, 3) if item.subscribers else None,
                "views_per_day": round(daily, 1),
                "peer_count": len(peers),
                "breakout_ratio": round(daily / baseline, 2) if baseline else None,
            })
    breakouts = sorted([row for row in videos if (row["breakout_ratio"] or 0) >= 1.5],
                      key=lambda row: row["breakout_ratio"], reverse=True)
    return {
        "source": imported.source, "observed_at": observed,
        "method": "Views per day divided by the median for other videos from the same channel, format and age band. Three comparable uploads are required. Treat 1.5× as a hypothesis for research.",
        "videos": videos, "breakouts": breakouts,
        "channels": [{
            "channel": channel, "sampled_uploads": len(items),
            "first_sampled_upload": min(item.published_at for item in items),
            "last_sampled_upload": max(item.published_at for item in items),
            "median_duration_seconds": median(durations) if (durations := [
                item.duration_seconds for item in items if item.duration_seconds is not None
            ]) else None,
            "formats": dict(Counter(item.format for item in items)),
        } for channel, items in by_channel.items()],
        "topics": [{"topic": name, "sampled_videos": count} for name, count in topics.most_common()],
        "brief_candidates": [{
            "topic": row["topic"], "reference": row["url"], "format": row["format"],
            "evidence": f"{row['breakout_ratio']}× its comparable-uploads baseline in the submitted sample.",
            "next_step": "Find an unanswered audience question on this topic and propose an original angle.",
        } for row in breakouts[:12]],
        "unavailable": ["audience demographics", "verified revenue", "channel growth over time", "Shorts classification for unknown formats"],
    }
