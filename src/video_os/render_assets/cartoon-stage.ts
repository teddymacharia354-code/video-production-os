import * as THREE from 'three';
import {buildCharacter, disposeCharacter} from 'upstream-cartoon/character/build';
import {blinkAt, faceChange, stepWalk} from 'upstream-cartoon/character/motion';

window.videoOsInit = (data) => {
  const renderer = new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true,alpha:false});
  renderer.setSize(data.width,data.height);
  document.querySelector('#root').append(renderer.domElement);
  const scene = new THREE.Scene();
  const g = data.graphic;
  const d = g.character;
  const profile = data.profile || {seed:31, coat:'#4F756C', trim:'#F5E1B1', headwear:'#C05832', proportions:1};
  scene.background = new THREE.Color(d.mood === 'night' ? '#2B414F' : '#D7C7A8');
  const camera = new THREE.PerspectiveCamera(34,data.width/data.height,.03,80);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(40,40), new THREE.MeshBasicMaterial({color:d.mood==='night'?'#384F53':'#92916E'}));
  ground.rotation.x = -Math.PI/2;
  scene.add(ground);
  const windows = new THREE.Group();
  for (let i=-2; i<=2; i++) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(.62,4,.30), new THREE.MeshBasicMaterial({color:i%2?'#AF896A':'#707B73'}));
    post.position.set(i*2.3,1.2,-3);
    windows.add(post);
  }
  scene.add(windows);
  const lamp = new THREE.Mesh(new THREE.SphereGeometry(.25,24,12),new THREE.MeshBasicMaterial({color:'#F3CA6C'}));
  lamp.position.set(1.38,1.70,-.58);
  scene.add(lamp);
  const style = {stripeA:profile.coat,stripeB:profile.trim,bandana:profile.headwear,dots:'#FFEDC8',
    skin:'#F7EBDD',skinShade:[.9,.91,.92],seed:profile.seed,width:profile.proportions,
    mark:{kind:'freckles',color:'#A3765E'}};
  const neutral = {mouth:'smirk', eyes:'moon'};
  const reaction = {mouth:'o', eyes:'O'};
  let actor;
  window.videoOsFrame = (index) => {
    const u=index/Math.max(1,data.frames-1), f=u*31.8;
    const gesture = d.action==='react'?Math.sin(Math.PI*Math.min(1,Math.max(0,(u-.16)/.67))):0;
    const walking = d.action==='walk' ? stepWalk({f0:0,origin:[-1,.25],heading:Math.PI/2,L:.70,width:.24,steps:3,height:1.23,drop:.15},f) : null;
    const x = walking?.hips[0] || 0;
    const angle = d.framing==='push_in'?-.28+u*.36:.16-u*.22;
    const distance = d.framing==='push_in'?5.9-u*.57:6.7;
    camera.position.set(x*.45+Math.sin(angle)*distance,1.94,Math.cos(angle)*distance);
    camera.lookAt(x*.50,1.75,0);
    if (actor) {scene.remove(actor); disposeCharacter(actor);}
    const face = faceChange(neutral,reaction,gesture);
    actor=buildCharacter({hips:walking?.hips||[0,1.21+.05*gesture,0],turn:d.action==='walk'?0.9:-.2+u*.3,
      footR:walking?.footR||{p:[-.29,.035,0],heading:0,toe:0},footL:walking?.footL||{p:[.31,.035,.08],heading:0,toe:0},
      handR:[x-.61,1.28+.84*gesture,.14+.26*gesture],handL:[x+.63,1.37+.24*Math.sin(u*Math.PI),.21],
      head:{turn:.12+gesture*.18,tilt:-.03-.11*gesture},face:{...face,blink:Math.max(face.blink||0,blinkAt(f,[10,26]))}},
      style,{cam:camera.position.toArray(),light:[-3,7,5],shadowStrength:.23});
    scene.add(actor);
    lamp.scale.setScalar(1+.15*gesture);
    renderer.render(scene,camera);
    return renderer.domElement.toDataURL('image/jpeg',.90);
  };
};
