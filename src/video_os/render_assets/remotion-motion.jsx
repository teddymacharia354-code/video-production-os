import React, {useRef, useLayoutEffect} from "react";
import {createRoot} from "react-dom/client";
import {AbsoluteFill, Sequence, useCurrentFrame, useVideoConfig, interpolate, spring} from "remotion";
import {Player} from "@remotion/player";

function Label({label, accent}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const reveal = spring({frame, fps, config: {damping: 16, mass: .6}});
  return <div style={{
    transform: "translateY(" + (1 - reveal) * 34 + "px)", opacity: Math.max(0, Math.min(reveal, 1)),
    padding: ".55em .8em", borderLeft: "5px solid " + accent, background: "#293744", borderRadius: 8,
    fontSize: "1em", width: "max-content", maxWidth: "100%",
  }}>{label}</div>;
}

function MotionTitle({title, labels, accent}) {
  const frame = useCurrentFrame();
  const {fps, width, durationInFrames} = useVideoConfig();
  const entry = interpolate(frame, [0, Math.min(durationInFrames - 1, Math.max(4, fps * .44))], [0, 1],
    {extrapolateLeft: "clamp", extrapolateRight: "clamp"});
  const unit = Math.min(width / 20, 54);
  return <AbsoluteFill data-video-os-frame={frame} style={{
    color:"#edf5f6", background:"linear-gradient(155deg,#101b27 20%,#213d43)", padding:"6% 9%", boxSizing:"border-box",
    fontFamily:"Arial, sans-serif", justifyContent:"center", gap:".75em", fontSize:unit * .52, overflow:"hidden",
  }}>
    <div style={{width: 105 * (.25 + entry), height: 5, background: accent}} />
    <div style={{fontSize: unit, fontWeight: 760, lineHeight: 1.1,
      transform: "translateX(" + (1-entry) * 28 + "px)", opacity: .12 + .88 * entry}}>{title}</div>
    {labels.slice(0, 4).map((label, index) => {
      const at = Math.min(durationInFrames-1, Math.max(1, Math.round(fps * (.35 + index * .28))));
      return <Sequence key={index} from={at} layout="none">
        <Label label={label} accent={accent}/>
      </Sequence>;
    })}
  </AbsoluteFill>;
}

function App({spec}) {
  const player = useRef(null);
  useLayoutEffect(() => {
    window.videoOsSeek = frame => player.current.seekTo(frame);
  }, []);
  return <Player ref={player} component={MotionTitle} inputProps={spec} fps={spec.fps}
      compositionWidth={spec.width} compositionHeight={spec.height} durationInFrames={spec.frames}
      controls={false} clickToPlay={false} showPosterWhenUnplayed={false}
      style={{width:spec.width,height:spec.height}} overflowVisible={false}/>;
}

window.videoOsInstall = spec => createRoot(document.getElementById("root")).render(<App spec={spec}/>);
