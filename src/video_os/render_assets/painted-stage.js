// Original scene through the pinned ClaudeAnimationBase p5.brush and paper helpers.
const input = window.productionScene;
window.LOOP = (t) => {
  const u = t / input.duration;
  boilSeed('ridge');
  paint([[0,770],[360,540],[700,720],[1120,490],[1600,680],[1920,560],[1920,1080],[0,1080]],
    {wash:'#45666b',washOp:255,fill:'#5c7880',fillOp:155,ink:'#26393b',sw:3});
  boilSeed('shore');
  paint([[0,865],[525,705],[895,800],[1320,676],[1920,790],[1920,1080],[0,1080]],
    {wash:'#CED8AC',washOp:255,fill:'#55765f',fillOp:170,ink:'#3A6053',sw:3});
  const x=lerp(300,1550,ease(u)),y=lerp(630,390,ease(u))-.15*Math.sin(u*Math.PI)*400;
  boilSeed('lantern');
  const halo=ellPts(x,y,150+40*Math.sin(u*Math.PI),125,23);
  paint(halo,{wash:'#F1CD76',washOp:150,fill:'#D98C34',fillOp:70,ink:null});
  paint([[x-49,y-32],[x-38,y+55],[x+37,y+55],[x+48,y-32]],{wash:'#914832',washOp:240,ink:'#503D40',sw:3});
  paint([[x-30,y-18],[x-23,y+39],[x+23,y+39],[x+30,y-18]],{wash:'#F6D686',washOp:255,ink:'#C37E37',sw:2});
};
window.videoOsFrame = (t) => window.renderAt(t,'image/jpeg',.92);
