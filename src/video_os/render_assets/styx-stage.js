import * as THREE from 'three';
import {createStyxActor, defineStyxCharacter, updateStyxCharacters} from 'upstream-styx/styx/characters.mjs';
import {addStyxLighting} from 'upstream-styx/styx/lighting.mjs';

window.videoOsInit = (input) => {
  const {graphic, profile, width, height, fps, frames} = input;
  const renderer = new THREE.WebGLRenderer({preserveDrawingBuffer:true,antialias:true});
  renderer.setSize(width,height);
  document.querySelector('#root').append(renderer.domElement);
  const world = new THREE.Scene();
  world.background = new THREE.Color('#BEC6B4');
  const camera = new THREE.PerspectiveCamera(33,width/height,.05,90);
  const {sun,sky} = addStyxLighting(world,'day',{shadows:false});
  sun.position.set(4,5,3);
  sky.intensity=.7;
  const ground=new THREE.Mesh(new THREE.PlaneGeometry(24,24),new THREE.MeshStandardMaterial({color:'#8B947B'}));
  ground.rotation.x=-Math.PI/2;
  world.add(ground);
  for (const x of [-2,0,2]) {
    const facade=new THREE.Mesh(new THREE.BoxGeometry(1.5,2.3,.3),new THREE.MeshStandardMaterial({color:'#A8ACA0'}));
    facade.position.set(x,1.1,-2);
    world.add(facade);
  }
  const coat=profile?.coat || '#376A72', trim=profile?.trim || '#E5C98E';
  const who=defineStyxCharacter('os-lead',{base:'youngman',
    look:{main:coat,second:trim,hatCol:profile?.headwear||'#BF7152',scale:profile?.proportions||1}});
  const direction=graphic.character;
  const actor=createStyxActor(world,{who,p:[0,0,0],expr:'worried',act:'think'});
  window.videoOsFrame = (index) => {
    const t=index/fps, u=index/Math.max(1,frames-1), reaction=u>.34;
    actor.state.act=direction.action==='walk'?'walk':reaction?'present':'think';
    actor.state.expr=reaction?'surprised':'worried';
    actor.state.hands={right:reaction?'open':'fist'};
    actor.state.lf=index;
    actor.state.p=direction.action==='walk'?[-.7+u*1.4,0,0]:[0,0,0];
    const angle=-.26+u*.45;
    const distance=direction.framing==='push_in'?4.1-u*.72:4.5;
    camera.position.set(Math.sin(angle)*distance,1.50,Math.cos(angle)*distance);
    camera.lookAt(0,.82,0);
    updateStyxCharacters(world,camera,t,'day',0,{litCharacters:true});
    renderer.render(world,camera);
    return renderer.domElement.toDataURL('image/jpeg',.9);
  };
};
