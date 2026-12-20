// Optional source for the shared native UI ornaments. Regenerate with Node and sharp.
const sharp = require('sharp');
const path = require('node:path');
const metals = {
  Bronze: ['#311604','#87401a','#cb7838','#ffdc95'],
  Silver: ['#161d27','#435160','#9ea7b0','#f7ffff'],
  Gold: ['#361a01','#a45a11','#fab331','#fff2ab']
};
const ramp = (id,colors,x=1,y=1) => '<linearGradient id="'+id+'" x2="'+x+'" y2="'+y+'">'+
  colors.map((color,i)=>'<stop offset="'+i/(colors.length-1)+'" stop-color="'+color+'"/>').join('')+'</linearGradient>';
function draw(file,w,h,s) {
  return sharp(Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="'+w*2+'" height="'+h*2+'" viewBox="0 0 '+w+' '+h+'">'+s+'</svg>'))
     .png({palette:true,colors:128}).toFile(path.join(__dirname,file+'.png'));
}
const corners = (w,h,shape)=>[[0,0,1,1],[w,0,-1,1],[w,h,-1,-1],[0,h,1,-1]].map(([x,y,a,b])=>
   '<g transform="translate('+x+' '+y+') scale('+a+' '+b+')">'+shape+'</g>').join('');
const line = (d,stroke,n) => '<path d="'+d+'" stroke="'+stroke+'" fill="none" stroke-width="'+n+'"/>';
async function paint(){
  for (const [metal,[a,b,c,d]] of Object.entries(metals)){
    const defs=ramp('metal',[d,c,b,c,d,b,c,a,b,d,c,b,d,c,b,d])+
      ramp('edge',[a,d,b,d,c,a,d],.75,.6);
    const frame=[a,'url(#edge)',d,'url(#metal)',b,a,'url(#metal)',a,c,'#100a04']
      .map((color,i)=>'<rect x="'+(i+.5)+'" y="'+(i+.5)+'" width="'+(399-i*2)+'" height="'+(509-i*2)+'" rx="3" stroke="'+color+'" stroke-width="1.45" fill="none"/>').join('');
    const curl='M6 48Q9 28 23 19Q35 11 43 12Q49 12 48 15Q46 20 43 16 M12 35Q13 23 23 26Q28 29 23 33Q17 33 21 29 M10 10L18 12L12 18Z';
    await draw(metal,400,510,defs+frame+corners(400,510,
       '<path fill="'+a+'" d="M7 7H56 Q16 10 7 56Z"/>'+line(curl,a,4)+line(curl,'url(#metal)',2.6)+
       '<circle cx="6" cy="6" r="4" fill="url(#edge)" stroke="'+a+'"/><circle cx="5" cy="5" r="1" fill="'+d+'"/>'));
  }
  const leather=ramp('l',['#1d0f06','#845432','#422615','#ae7443','#372113'],1,.4);
  const gold=ramp('g',['#352109','#c48035','#ffe6ab','#815526','#fff4bd','#693407']);
  let plates='';
  for(let i=0;i<6;i++) plates+='<g transform="translate('+(i*10)+' '+(9-i*1.6)+') rotate(-17)"><rect x="0" y="12" width="13" height="49" rx="3" fill="url(#g)" stroke="#180d05"/><rect x="2" y="16" width="9" height="39" fill="#273531"/><circle cx="6" cy="51" r="2" fill="url(#g)"/></g>';
  await draw('Clasp',88,103,leather+gold+'<g stroke="#170e06" stroke-width="2"><path fill="url(#l)" d="M6 34L22 4H86L73 50L63 94L4 69Z"/>'+plates+
   '<path fill="url(#l)" d="M4 35L22 3H78L70 19L6 69L2 66Z M6 64L65 86L62 99L5 75Z"/>'+
   '<path fill="url(#g)" d="M11 45L39 23L52 39L23 61Z M18 45L25 54L45 38L38 30Z" fill-rule="evenodd"/>'+
   '<path fill="url(#g)" d="M21 45L35 36L31 46Z M11 70L39 79L14 76Z"/></g>');
  let seed=501;
  function noise(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;}
  for(const name of ['Leather','Wood']){
    const size=160, data=Buffer.alloc(size*size*3);
    for(let i=0;i<size*size;i++){
      const x=i%size/size*2*Math.PI,y=Math.floor(i/size)/size*2*Math.PI;
      const wood=Math.sin(y*31+2*Math.sin(x)+3*Math.cos(y*4+x))+Math.sin(y*19+Math.cos(3*x+y));
      const t=name==='Wood'?48+11*wood+32*(noise()-.5):67+6*Math.cos(8*x+7*y)+4*Math.cos(9*x-8*y)+35*(noise()-.5);
      data.set([t,t*.59,t*.29],i*3);
    }
    await sharp(data,{raw:{width:size,height:size,channels:3}}).png({palette:true,colors:36}).toFile(path.join(__dirname,name+'.png'));
  }
}
paint().catch(error=>{console.error(error);process.exitCode=1;});
