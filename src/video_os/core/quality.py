"""Sample an exported video for contact sheets and black-frame detection."""

from pathlib import Path

import av
from PIL import Image, ImageOps, ImageStat

from video_os.core.archive import ArchiveError


def sample_export(source: Path, duration: float, output: Path) -> dict:
    count = min(12, max(4, int(duration / 2)))
    columns = min(4, count)
    rows = (count + columns - 1) // columns
    thumb = 200, 116
    sheet = Image.new("RGB", (thumb[0] * columns, thumb[1] * rows), "#161917")
    black = 0
    try:
        with av.open(str(source), options={"protocol_whitelist": "file"}) as media:
            stream = media.streams.video[0]
            stream.codec_context.thread_count = 1
            for i in range(count):
                timestamp = duration * (i + 0.5) / count
                media.seek(round(timestamp * av.time_base))
                frame = next(
                    (frame for frame in media.decode(stream) if frame.time is not None and frame.time >= timestamp - 0.06),
                    None,
                )
                if frame is None:
                    raise ArchiveError("Export could not be decoded at a sampled time")
                image = ImageOps.contain(frame.to_image(), thumb, method=Image.Resampling.BILINEAR)
                if ImageStat.Stat(image.convert("L")).mean[0] < 10:
                    black += 1
                x = (i % columns) * thumb[0] + (thumb[0] - image.width) // 2
                y = (i // columns) * thumb[1] + (thumb[1] - image.height) // 2
                sheet.paste(image, (x, y))
    except (av.FFmpegError, IndexError, OSError, ValueError):
        raise ArchiveError("Export could not be decoded for visual QA") from None
    sheet.save(output, format="PNG")
    return {"sampled_frames": count, "sampled_black_frames": black, "sampled_black_frame_ratio": black / count}
