const fs=require("node:fs");
const escapeXml=s=>s.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
const toSvg=({width,height,background},layers)=>[
  `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
  `<rect width="100%" height="100%" fill="${background}"/>`,
  ...layers.map(({id,text,x,y,size,color})=>
    `<text id="${id}" xml:space="preserve" x="${x}" y="${y+size}" fill="${color}" font-size="${size}" font-family="PingFang SC, Noto Sans CJK SC, sans-serif" font-weight="600">${escapeXml(text)}</text>`),
  '</svg>'
].join("\n");
const validColor=c=>typeof c==="string" && /^#[0-9a-f]{6}$/i.test(c);
const overlaps=([a,b,c,d],[x,y,w,h])=>x<a+c && a<x+w && y<b+d && b<y+h;
function proof(data,originals) {
  const {width:W,height:H,background,avoid,layers}=data;
  if(data.error)throw Error(String(data.error));
  if(![W,H].every(x=>Number.isInteger(x)&&x>0&&x<=32768)||!validColor(background)||!Array.isArray(avoid)||!Array.isArray(layers)||!layers.length||layers.length>24)throw Error("检查画幅、背景、禁入区与图层数量");
  function bounds(box){
    if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))throw Error("坐标格式无效");
    const [x,y,w,h]=box;
    if(x<0||y<0||w<=0||h<=0||x+w>W+1e-6||y+h>H+1e-6)throw Error("越界 "+box);
  }
  avoid.forEach(bounds);
  const used=[...avoid];
  const art=layers.map(({x,y,w,size,color,text},i)=>{
    const id="line-"+(i+1);
    if(!validColor(color)||!Number.isFinite(size)||size<=0||typeof text!=="string"||!text.trim()||/[\x00-\x1f\u2028\u2029\uFFFE\uFFFF\uD800-\uDFFF]/u.test(text))throw Error("检查单行文案或颜色 "+id);
    const box=[x,y,w,size*1.2];
    bounds(box);
    if(used.some(b=>overlaps(b,box)))throw Error("文字框相交或覆盖保留区 "+id);
    used.push(box);
    const em=[...text].reduce((v,c)=>v+(/[0-9]/.test(c)?0.7:c===" "?0.4:1),0);
    if(1.05*em*size>w+1e-6)throw Error("估算字宽超限，请扩框或按语义拆行 "+id);
    return {id,text,color,x,y,size};
  });
  if(originals !== undefined && (!Array.isArray(originals)||!originals.every(x=>typeof x==="string")||originals.join("")!==art.map(a=>a.text).join("")))throw Error("文案与原文不符");
  return toSvg(data,art);
}
module.exports=proof;
if(require.main===module && process.argv[2]==="--stdin"){
  try {
    const {layout,originals}=JSON.parse(fs.readFileSync(0,"utf8"));
    if(!Array.isArray(originals))throw Error("请提供逐行原文");
    process.stdout.write(proof(layout,originals));
  } catch(error) {
    process.stderr.write(error.message);
    process.exitCode=1;
  }
} else if(require.main===module){
  const read=f=>JSON.parse(fs.readFileSync(f,"utf8"));
  const [input,output,original]=process.argv.slice(2);
  if(!output?.endsWith(".svg"))throw Error("node proof.cjs 排样.json 输出.svg [逐条原文.json]");
  const svg=proof(read(input),original?read(original):undefined);
  fs.writeFileSync(output,svg,{flag:"wx"});
  console.log("已写入 "+output+"。宽度为估算，请在目标字体与目标尺寸复核。");
}
