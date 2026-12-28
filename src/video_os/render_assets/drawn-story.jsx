import React from 'react';
import {createRoot} from 'react-dom/client';
import {Player} from '@remotion/player';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {Scene} from 'upstream-story/Scene';

// The original scene places its illustration below pixel 382, even in a small export.
const layoutHeight = 1080;

function Drawing({data}) {
  const frame = useCurrentFrame();
  const scene = {id: 'production', text: '', visual: '', shot: 'illustration_reveal',
    duration_sec: data.duration, layers: ['bw_full', 'color'], assets: {bw: 'plate.png', color: 'plate.png'}};
  return <AbsoluteFill data-video-os-frame={frame}>
    <Scene scene={scene}/>
    <div style={{position:'absolute', top:'11%', left:'11%', right:'11%', color:'#243037',
      fontFamily:'Noto Sans, sans-serif', fontSize: Math.round(layoutHeight*.065)}}>{data.graphic.title}</div>
  </AbsoluteFill>;
}
window.videoOsInit = (data) => {
  createRoot(document.getElementById('root')).render(<Player component={Drawing} inputProps={{data}}
    durationInFrames={data.frames} compositionWidth={Math.round(layoutHeight * data.width / data.height)}
    compositionHeight={layoutHeight} fps={data.fps}
    style={{width:data.width,height:data.height}} controls={false} ref={(player) => {
      if (player) window.videoOsFrame = (frame) => {player.seekTo(frame);};
    }}/>);
};
