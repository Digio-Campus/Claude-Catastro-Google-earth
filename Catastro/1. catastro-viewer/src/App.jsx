import { useState, useEffect, useRef, useCallback } from "react";
import * as THREE from "three";

// ── Visor3D use-code colour palette ────────────────────────────────────────
const USE_RGB = {
  V:[232,160,174], C:[232,134,46],  O:[74,170,120],  I:[142,170,200],
  G:[212,170,0],   E:[122,184,212], K:[120,200,120],  P:[192,144,106],
  R:[170,96,204],  T:[238,85,153],  A:[144,144,144],  J:[150,200,64],
  COM:[200,200,200], PTO:[232,232,232], TZA:[216,204,136], AAP:[160,160,184],
  AES:[160,160,184], SOP:[192,192,152], DEFAULT:[160,160,160],
};
const USE_LABEL = {
  V:"Vivienda", C:"Comercio", O:"Oficina", I:"Industrial", G:"Hotel",
  E:"Enseñanza", K:"Deportivo", P:"Público", R:"Religioso", T:"Espectáculos",
  A:"Almacén", COM:"Común", PTO:"Patio", TZA:"Terraza", AAP:"Aparcamiento",
};
function getRGB(code) {
  if (!code) return USE_RGB.DEFAULT;
  const u = code.toUpperCase().trim();
  return USE_RGB[u] || USE_RGB[u[0]] || USE_RGB.DEFAULT;
}
function getThreeHex(code) {
  const [r,g,b] = getRGB(code);
  return (r << 16) | (g << 8) | b;
}
function getLabel(code) {
  if (!code) return "Desconocido";
  const u = code.toUpperCase().trim();
  return USE_LABEL[u] || USE_LABEL[u[0]] || code;
}

// ── Coordinate helpers ──────────────────────────────────────────────────────
function toLocalXZ(coords) {
  const cx = coords.reduce((s,p)=>s+p[0],0)/coords.length;
  const cy = coords.reduce((s,p)=>s+p[1],0)/coords.length;
  const cosLat = Math.cos(cy*Math.PI/180);
  return coords.map(([lo,la])=>[(lo-cx)*111319*cosLat,(la-cy)*110574]);
}
function extractJSON(text) {
  const s = text.indexOf("{"), e = text.lastIndexOf("}");
  if (s===-1||e===-1) return null;
  try { return JSON.parse(text.substring(s,e+1)); } catch { return null; }
}

// ── Three.js geometry builder ───────────────────────────────────────────────
function buildGroup(data, mode) {
  const grp = new THREE.Group();
  const { footprint=[], floors=4, height_m, use="V" } = data;
  if (!footprint.length) return grp;
  const nF = Math.max(1, Math.min(floors,60));
  const totH = height_m || nF*3;
  const flH = totH/nF;
  const pts = toLocalXZ(footprint);
  const shape = new THREE.Shape(pts.map(([x,z])=>new THREE.Vector2(x,z)));
  const baseColor = new THREE.Color(getThreeHex(use));

  const addSlab = (zBot, zTop, tint) => {
    const h = zTop-zBot;
    if (h<=0) return;
    const geo = new THREE.ExtrudeGeometry(shape,{depth:h,bevelEnabled:false});
    geo.rotateX(-Math.PI/2); geo.translate(0,zBot,0);
    const col = baseColor.clone().lerp(new THREE.Color(1,1,1), tint);
    const mat = new THREE.MeshPhongMaterial({color:col,shininess:18,specular:0x222222});
    grp.add(new THREE.Mesh(geo,mat));
    const wire = new THREE.EdgesGeometry(geo);
    grp.add(new THREE.LineSegments(wire,new THREE.LineBasicMaterial({color:0x000000,opacity:.12,transparent:true})));
  };

  if (mode==="solid") {
    addSlab(0, totH, 0);
  } else {
    const GAP=0.05;
    for (let i=0;i<nF;i++) addSlab(i*flH+GAP,(i+1)*flH-GAP, i/(Math.max(nF-1,1))*0.12);
  }
  return grp;
}

// ── OBJ exporter ────────────────────────────────────────────────────────────
function generateOBJ(data, mode) {
  const { footprint=[], floors=4, height_m, use="V" } = data;
  const nF = Math.max(1,Math.min(floors,60));
  const totH = height_m||nF*3, flH=totH/nF;
  const pts = toLocalXZ(footprint);
  const n = pts.length;
  const [r8,g8,b8]=getRGB(use);
  const slabs = mode==="solid"
    ? [{zBot:0,zTop:totH,i:0}]
    : Array.from({length:nF},(_,i)=>({i,zBot:i*flH+.06,zTop:(i+1)*flH-.06}));

  let obj=`# Catastro 3D · ${use} (${getLabel(use)})\nmtllib model.mtl\n\n`;
  let mtl=`newmtl mat\nKd ${(r8/255).toFixed(4)} ${(g8/255).toFixed(4)} ${(b8/255).toFixed(4)}\nKa .15 .15 .15\nKs .05 .05 .05\nNs 10\n`;

  let vi=1;
  for (const {i,zBot,zTop} of slabs) {
    obj+=`o floor_${i}\nusemtl mat\n`;
    for (const [x,z] of pts) obj+=`v ${x.toFixed(3)} ${zBot.toFixed(3)} ${z.toFixed(3)}\n`;
    for (const [x,z] of pts) obj+=`v ${x.toFixed(3)} ${zTop.toFixed(3)} ${z.toFixed(3)}\n`;
    for (let k=1;k<n-1;k++) obj+=`f ${vi} ${vi+k+1} ${vi+k}\n`;
    for (let k=1;k<n-1;k++) obj+=`f ${vi+n} ${vi+n+k} ${vi+n+k+1}\n`;
    for (let j=0;j<n;j++) {
      const a=vi+j,b=vi+(j+1)%n,c=vi+n+(j+1)%n,d=vi+n+j;
      obj+=`f ${a} ${b} ${c}\nf ${a} ${c} ${d}\n`;
    }
    vi+=2*n; obj+="\n";
  }
  return {obj,mtl};
}

// ── GLTF exporter ────────────────────────────────────────────────────────────
function generateGLTF(data, mode) {
  const { footprint=[], floors=4, height_m, use="V" } = data;
  const nF=Math.max(1,Math.min(floors,60));
  const totH=height_m||nF*3, flH=totH/nF;
  const pts=toLocalXZ(footprint), n=pts.length;
  const slabs = mode==="solid"
    ? [{zBot:0,zTop:totH}]
    : Array.from({length:nF},(_,i)=>({zBot:i*flH+.06,zTop:(i+1)*flH-.06}));

  const verts=[], idxs=[];
  let vOff=0;
  for (const {zBot,zTop} of slabs) {
    for (const [x,z] of pts){ verts.push(x,zBot,z); }
    for (const [x,z] of pts){ verts.push(x,zTop,z); }
    for (let k=1;k<n-1;k++){ idxs.push(vOff,vOff+k+1,vOff+k); }
    for (let k=1;k<n-1;k++){ idxs.push(vOff+n,vOff+n+k,vOff+n+k+1); }
    for (let j=0;j<n;j++){
      const a=vOff+j,b=vOff+(j+1)%n,c=vOff+n+(j+1)%n,d=vOff+n+j;
      idxs.push(a,b,c,a,c,d);
    }
    vOff+=2*n;
  }

  const posArr=new Float32Array(verts), idxArr=new Uint32Array(idxs);
  const combined=new Uint8Array(posArr.byteLength+idxArr.byteLength);
  combined.set(new Uint8Array(posArr.buffer),0);
  combined.set(new Uint8Array(idxArr.buffer),posArr.byteLength);
  let b64=""; for (let i=0;i<combined.length;i++) b64+=String.fromCharCode(combined[i]);

  const xs=verts.filter((_,i)=>i%3===0), ys=verts.filter((_,i)=>i%3===1), zs=verts.filter((_,i)=>i%3===2);
  const [r8,g8,b8]=getRGB(use);

  return JSON.stringify({
    asset:{version:"2.0",generator:"Catastro Viewer"},
    scene:0, scenes:[{nodes:[0]}], nodes:[{mesh:0,name:`building_${use}`}],
    meshes:[{name:`building_${use}`,primitives:[{attributes:{POSITION:0},indices:1,material:0,mode:4}]}],
    materials:[{name:`use_${use}`,pbrMetallicRoughness:{baseColorFactor:[r8/255,g8/255,b8/255,1],metallicFactor:0,roughnessFactor:.8},doubleSided:true}],
    accessors:[
      {bufferView:0,componentType:5126,count:posArr.length/3,type:"VEC3",min:[Math.min(...xs),Math.min(...ys),Math.min(...zs)],max:[Math.max(...xs),Math.max(...ys),Math.max(...zs)]},
      {bufferView:1,componentType:5125,count:idxArr.length,type:"SCALAR"},
    ],
    bufferViews:[
      {buffer:0,byteOffset:0,byteLength:posArr.byteLength,target:34962},
      {buffer:0,byteOffset:posArr.byteLength,byteLength:idxArr.byteLength,target:34963},
    ],
    buffers:[{byteLength:combined.length,uri:`data:application/octet-stream;base64,${btoa(b64)}`}],
  },null,2);
}

// ── OBJ parser for uploaded files ───────────────────────────────────────────
function parseOBJ(text) {
  const verts=[], groups=[];
  let cur=null;
  for (const raw of text.split("\n")) {
    const line=raw.trim(); const p=line.split(/\s+/);
    if (p[0]==="v") verts.push([+p[1],+p[2],+p[3]]);
    else if (p[0]==="usemtl"||p[0]==="o") {
      const code=p[1]?.startsWith("use_") ? p[1].slice(4) : null;
      cur={name:p[1],faces:[],color:new THREE.Color(getThreeHex(code))};
      groups.push(cur);
    } else if (p[0]==="f") {
      if (!cur){cur={name:"default",faces:[],color:new THREE.Color(.6,.6,.6)};groups.push(cur);}
      const fv=p.slice(1).map(s=>+s.split("/")[0]-1);
      for (let i=1;i<fv.length-1;i++) cur.faces.push([fv[0],fv[i],fv[i+1]]);
    }
  }
  const grp=new THREE.Group();
  for (const g of groups) {
    if (!g.faces.length) continue;
    const geo=new THREE.BufferGeometry();
    const pos=new Float32Array(g.faces.length*9);
    g.faces.forEach(([a,b,c],i)=>{
      const [ax,ay,az]=verts[a]||[0,0,0],[bx,by,bz]=verts[b]||[0,0,0],[cx2,cy,cz]=verts[c]||[0,0,0];
      pos.set([ax,ay,az,bx,by,bz,cx2,cy,cz],i*9);
    });
    geo.setAttribute("position",new THREE.BufferAttribute(pos,3));
    geo.computeVertexNormals();
    const mat=new THREE.MeshPhongMaterial({color:g.color,shininess:15,side:THREE.DoubleSide});
    grp.add(new THREE.Mesh(geo,mat));
  }
  return grp;
}

// ── Anthropic API call ───────────────────────────────────────────────────────
async function fetchBuildingFromAPI(refcat) {
  const res = await fetch("https://api.anthropic.com/v1/messages",{
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({
      model:"claude-sonnet-4-20250514",
      max_tokens:1500,
      tools:[{type:"web_search_20250305",name:"web_search"}],
      system:"You are a building data extractor. Return ONLY valid JSON, no markdown or explanations.",
      messages:[{role:"user",content:
`Use web search to fetch this URL and extract the building data:
https://ovc.catastro.meh.es/INSPIRE/wfsBU.aspx?service=wfs&version=2.0.0&request=getfeature&StoredQuerie_id=GetBuildingByParcel&REFCAT=${refcat}&srsname=EPSG::4326

Return ONLY this JSON (no other text):
{"refcat":"${refcat}","address":"street address","municipality":"city","floors":<integer>,"height_m":<float or null>,"use":"<V|C|O|I|G|E|K|P|R|T|A|COM>","condition":"<functional|underConstruction|ruin>","footprint":[[lon,lat],…]}

If unavailable: {"error":"Cannot fetch data for ${refcat}"}`
      }],
    }),
  });
  const data = await res.json();
  const text = (data.content||[]).filter(b=>b.type==="text").map(b=>b.text).join("\n");
  const parsed = extractJSON(text);
  if (!parsed) throw new Error("No JSON returned from API");
  if (parsed.error) throw new Error(parsed.error);
  if (!parsed.footprint?.length) throw new Error("No footprint coordinates returned");
  return parsed;
}

// ── Download helper ──────────────────────────────────────────────────────────
function download(content, filename, type) {
  const blob=new Blob([content],{type});
  const url=URL.createObjectURL(blob);
  const a=document.createElement("a"); a.href=url; a.download=filename; a.click();
  URL.revokeObjectURL(url);
}

// ═══════════════════════════════════════════════════════════════════════
//  Main component
// ═══════════════════════════════════════════════════════════════════════
export default function CatastroViewer() {
  const mountRef  = useRef(null);
  const threeRef  = useRef({}); // scene, camera, renderer, modelGroup, animId
  const orbitRef  = useRef({ az:0.6, el:0.4, dist:80, tx:0, ty:8, tz:0, down:false, lx:0, ly:0 });

  const [tab,    setTab]    = useState("refcat");
  const [refcat, setRefcat] = useState("4258802XH6045N");
  const [mode,   setMode]   = useState("floors");
  const [format, setFormat] = useState("obj");
  const [status, setStatus] = useState("idle");
  const [msg,    setMsg]    = useState("");
  const [info,   setInfo]   = useState(null);
  const [bdata,  setBdata]  = useState(null);

  // ── init Three.js ──────────────────────────────────────────────────
  useEffect(()=>{
    const el = mountRef.current;
    if (!el) return;
    const W=el.clientWidth, H=el.clientHeight;

    const renderer = new THREE.WebGLRenderer({antialias:true});
    renderer.setSize(W,H); renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
    renderer.setClearColor(0x0b0d18);
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const fog = new THREE.FogExp2(0x0b0d18,.008);
    scene.fog = fog;

    const camera = new THREE.PerspectiveCamera(42,W/H,.1,2000);

    const amb = new THREE.AmbientLight(0xaabbcc,.45);
    scene.add(amb);
    const dir = new THREE.DirectionalLight(0xfff5e0,.9);
    dir.position.set(60,100,60); scene.add(dir);
    const fill = new THREE.DirectionalLight(0x8899ff,.25);
    fill.position.set(-40,20,-40); scene.add(fill);

    const grid = new THREE.GridHelper(400,40,0x1a1e30,0x141726);
    scene.add(grid);

    const modelGroup = new THREE.Group();
    scene.add(modelGroup);

    threeRef.current = {scene,camera,renderer,modelGroup};

    const updateCam = ()=>{
      const {az,el:elev,dist,tx,ty,tz}=orbitRef.current;
      camera.position.set(
        tx+dist*Math.cos(elev)*Math.sin(az),
        ty+dist*Math.sin(elev),
        tz+dist*Math.cos(elev)*Math.cos(az),
      );
      camera.lookAt(tx,ty,tz);
    };
    updateCam();

    let animId;
    const animate=()=>{ animId=requestAnimationFrame(animate); renderer.render(scene,camera); };
    animate();
    threeRef.current.animId=animId;
    threeRef.current.updateCam=updateCam;

    const onResize=()=>{
      const W2=el.clientWidth,H2=el.clientHeight;
      renderer.setSize(W2,H2); camera.aspect=W2/H2; camera.updateProjectionMatrix();
    };
    window.addEventListener("resize",onResize);

    return ()=>{
      cancelAnimationFrame(animId);
      window.removeEventListener("resize",onResize);
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  },[]);

  // ── orbit controls ──────────────────────────────────────────────────
  const onMouseDown=useCallback(e=>{
    orbitRef.current.down=true;
    orbitRef.current.lx=e.clientX;
    orbitRef.current.ly=e.clientY;
  },[]);
  const onMouseMove=useCallback(e=>{
    const o=orbitRef.current;
    if (!o.down) return;
    const dx=e.clientX-o.lx, dy=e.clientY-o.ly;
    o.lx=e.clientX; o.ly=e.clientY;
    o.az-=dx*.004;
    o.el=Math.max(-.1,Math.min(1.3,o.el-dy*.004));
    threeRef.current.updateCam?.();
  },[]);
  const onMouseUp=useCallback(()=>{ orbitRef.current.down=false; },[]);
  const onWheel=useCallback(e=>{
    const o=orbitRef.current;
    o.dist=Math.max(8,Math.min(400,o.dist*(1+e.deltaY*.001)));
    threeRef.current.updateCam?.();
  },[]);

  // ── load model into scene ───────────────────────────────────────────
  const loadMesh = useCallback((mesh)=>{
    const {modelGroup,updateCam}=threeRef.current;
    if (!modelGroup) return;
    while(modelGroup.children.length) modelGroup.remove(modelGroup.children[0]);
    modelGroup.add(mesh);
    const box=new THREE.Box3().setFromObject(mesh);
    const ctr=box.getCenter(new THREE.Vector3());
    const sz=box.getSize(new THREE.Vector3());
    const maxD=Math.max(sz.x,sz.y,sz.z);
    orbitRef.current.tx=ctr.x; orbitRef.current.ty=ctr.y; orbitRef.current.tz=ctr.z;
    orbitRef.current.dist=maxD*2.2;
    orbitRef.current.az=0.6; orbitRef.current.el=0.4;
    updateCam?.();
  },[]);

  // ── fetch building ──────────────────────────────────────────────────
  const handleFetch = async()=>{
    setStatus("loading"); setMsg("Querying INSPIRE WFS…"); setInfo(null); setBdata(null);
    try {
      const d = await fetchBuildingFromAPI(refcat.toUpperCase().trim());
      setBdata(d);
      setInfo({
        address:d.address||"—", municipality:d.municipality||"—",
        floors:d.floors, height:`${d.height_m||((d.floors||4)*3)} m`,
        use:d.use, label:getLabel(d.use), condition:d.condition||"—",
        verts:d.footprint?.length,
      });
      const mesh = buildGroup(d, mode);
      loadMesh(mesh);
      setStatus("done"); setMsg("");
    } catch(e) {
      setStatus("error"); setMsg(e.message);
    }
  };

  // ── re-render when mode changes ─────────────────────────────────────
  useEffect(()=>{
    if (!bdata) return;
    loadMesh(buildGroup(bdata, mode));
  },[mode, bdata]);

  // ── file upload ────────────────────────────────────────────────────
  const handleFile = useCallback(async(file)=>{
    if (!file) return;
    setStatus("loading"); setMsg(`Loading ${file.name}…`); setInfo(null);
    try {
      const text=await file.text();
      const ext=file.name.split(".").pop().toLowerCase();
      if (ext==="obj") {
        const mesh=parseOBJ(text);
        loadMesh(mesh);
        setStatus("done"); setMsg(""); setBdata(null);
      } else {
        setStatus("error"); setMsg("Only OBJ files supported for direct upload. For GLTF, use the refcat fetch.");
      }
    } catch(e){ setStatus("error"); setMsg(e.message); }
  },[loadMesh]);

  const [dragging,setDragging]=useState(false);
  const onDrop=useCallback(e=>{
    e.preventDefault(); setDragging(false);
    const file=e.dataTransfer.files?.[0];
    if (file) handleFile(file);
  },[handleFile]);

  // ── download ───────────────────────────────────────────────────────
  const handleDownload=()=>{
    if (!bdata) return;
    const rc=bdata.refcat||"building";
    if (format==="obj") {
      const {obj,mtl}=generateOBJ(bdata,mode);
      download(obj,`${rc}_model.obj`,"text/plain");
      setTimeout(()=>download(mtl,`${rc}_model.mtl`,"text/plain"),200);
    } else {
      const gltf=generateGLTF(bdata,mode);
      download(gltf,`${rc}_model.gltf`,"model/gltf+json");
    }
  };

  // ── styles ─────────────────────────────────────────────────────────
  const s = {
    root:{display:"flex",height:"620px",fontFamily:"var(--font-mono, 'Courier New', monospace)",fontSize:"12px",border:"0.5px solid var(--color-border-tertiary)",borderRadius:"var(--border-radius-lg)",overflow:"hidden"},
    sidebar:{width:"250px",minWidth:"250px",background:"#0d1020",borderRight:"0.5px solid #1c2038",display:"flex",flexDirection:"column",overflow:"hidden"},
    header:{padding:"14px 16px 10px",borderBottom:"0.5px solid #1c2038"},
    logo:{fontSize:"11px",letterSpacing:"2px",color:"#e87a28",fontWeight:"500",textTransform:"uppercase"},
    subtitle:{fontSize:"10px",color:"#4a5270",marginTop:"2px"},
    tabs:{display:"flex",borderBottom:"0.5px solid #1c2038"},
    tab:{flex:1,padding:"8px 0",textAlign:"center",fontSize:"11px",cursor:"pointer",letterSpacing:"1px",border:"none",background:"transparent",color:"#4a5270",fontFamily:"inherit"},
    tabA:{color:"#e87a28",borderBottom:"1.5px solid #e87a28"},
    body:{flex:1,padding:"14px 14px",overflowY:"auto",display:"flex",flexDirection:"column",gap:"12px"},
    label:{fontSize:"10px",color:"#4a5270",letterSpacing:"1px",marginBottom:"4px",display:"block"},
    input:{width:"100%",boxSizing:"border-box",background:"#080a14",border:"0.5px solid #2a2e45",borderRadius:"6px",color:"#cdd4f0",padding:"8px 10px",fontSize:"12px",fontFamily:"inherit",outline:"none"},
    radioRow:{display:"flex",gap:"8px"},
    radio:{display:"flex",alignItems:"center",gap:"5px",cursor:"pointer",color:"#8891b0",fontSize:"11px"},
    radioA:{color:"#e87a28"},
    btn:{width:"100%",padding:"8px",background:"#e87a28",border:"none",borderRadius:"6px",color:"#0d0f1a",fontSize:"11px",fontWeight:"500",cursor:"pointer",letterSpacing:"1px",fontFamily:"inherit"},
    btnSec:{width:"100%",padding:"7px",background:"transparent",border:"0.5px solid #2a2e45",borderRadius:"6px",color:"#8891b0",fontSize:"11px",cursor:"pointer",letterSpacing:"1px",fontFamily:"inherit"},
    dropzone:{border:"0.5px dashed #2a2e45",borderRadius:"8px",padding:"28px 12px",textAlign:"center",cursor:"pointer",color:"#4a5270",fontSize:"11px"},
    dropzoneA:{borderColor:"#e87a28",color:"#e87a28"},
    infoBox:{background:"#080a14",border:"0.5px solid #1c2038",borderRadius:"8px",padding:"10px 12px",display:"flex",flexDirection:"column",gap:"5px"},
    infoRow:{display:"flex",justifyContent:"space-between",fontSize:"10px"},
    infoKey:{color:"#4a5270"},
    infoVal:{color:"#cdd4f0",fontWeight:"500",maxWidth:"130px",textAlign:"right",overflow:"hidden",textOverflow:"ellipsis",whiteSpace:"nowrap"},
    badge:{display:"inline-block",padding:"1px 8px",borderRadius:"4px",fontSize:"10px",background:"#1c2038",color:"#8891b0"},
    statusBar:{padding:"8px 14px",borderTop:"0.5px solid #1c2038",fontSize:"10px",color:"#4a5270",background:"#090b18",letterSpacing:"0.5px"},
    error:{color:"#e84a4a"},
    success:{color:"#4ab87a"},
    loader:{display:"flex",alignItems:"center",gap:"6px",color:"#6072a0"},
    viewport:{flex:1,position:"relative",cursor:"grab"},
    corner:{position:"absolute",bottom:"10px",right:"12px",fontSize:"10px",color:"#2a3050",letterSpacing:"1px",pointerEvents:"none"},
    sep:{borderTop:"0.5px solid #1c2038",margin:"0 -14px"},
    legend:{display:"flex",flexWrap:"wrap",gap:"4px"},
    dot:{width:"8px",height:"8px",borderRadius:"2px",display:"inline-block",marginRight:"4px"},
  };

  const statusContent = status==="loading"
    ? <div style={s.loader}><span style={{animation:"spin 1s linear infinite",display:"inline-block"}}>◌</span><span>{msg}</span></div>
    : status==="error" ? <span style={s.error}>⚠ {msg}</span>
    : status==="done" ? <span style={s.success}>✓ model loaded</span>
    : <span>Drag to orbit · scroll to zoom</span>;

  return (
    <div>
      <style>{`@keyframes spin{to{transform:rotate(360deg)}} ::-webkit-scrollbar{width:4px;background:#080a14} ::-webkit-scrollbar-thumb{background:#1c2038;border-radius:2px}`}</style>
      <div style={s.root}>

        {/* ── SIDEBAR ── */}
        <div style={s.sidebar}>

          <div style={s.header}>
            <div style={s.logo}>Catastro 3D</div>
            <div style={s.subtitle}>INSPIRE WFS viewer</div>
          </div>

          {/* Tabs */}
          <div style={s.tabs}>
            {[["refcat","Referencia"],["file","Archivo"]].map(([k,lbl])=>(
              <button key={k} style={{...s.tab,...(tab===k?s.tabA:{})}} onClick={()=>setTab(k)}>{lbl}</button>
            ))}
          </div>

          <div style={s.body}>

            {tab==="refcat" ? (<>
              <div>
                <span style={s.label}>Referencia catastral</span>
                <input style={s.input} value={refcat} onChange={e=>setRefcat(e.target.value)}
                  onKeyDown={e=>e.key==="Enter"&&handleFetch()} placeholder="4258802XH6045N" spellCheck={false}/>
              </div>

              <div>
                <span style={s.label}>Visualización</span>
                <div style={s.radioRow}>
                  {[["floors","Por plantas"],["solid","Sólido"]].map(([k,lbl])=>(
                    <label key={k} style={{...s.radio,...(mode===k?s.radioA:{})}}>
                      <input type="radio" checked={mode===k} onChange={()=>setMode(k)} style={{accentColor:"#e87a28"}}/>
                      {lbl}
                    </label>
                  ))}
                </div>
              </div>

              <button style={s.btn} onClick={handleFetch} disabled={status==="loading"}>
                {status==="loading" ? "Cargando…" : "▶  Cargar edificio"}
              </button>

              {info && (<>
                <div style={s.sep}/>
                <div>
                  <span style={s.label}>Información</span>
                  <div style={s.infoBox}>
                    {[
                      ["Refcat",info.address?`${bdata?.refcat}`:"—"],
                      ["Dirección",info.address],
                      ["Municipio",info.municipality],
                      ["Plantas",info.floors],
                      ["Altura",info.height],
                      ["Uso",`${info.use} — ${info.label}`],
                    ].map(([k,v])=>(
                      <div key={k} style={s.infoRow}>
                        <span style={s.infoKey}>{k}</span>
                        <span style={s.infoVal}>{String(v??"—")}</span>
                      </div>
                    ))}
                    <div style={{...s.infoRow,marginTop:"4px"}}>
                      <span style={s.infoKey}>Color</span>
                      <span style={{...s.badge}}>
                        <span style={{...s.dot,background:`rgb(${getRGB(info.use).join(",")})`}}/>
                        {info.use}
                      </span>
                    </div>
                  </div>
                </div>
              </>)}

            </>) : (<>
              <div>
                <span style={s.label}>Cargar archivo OBJ</span>
                <div
                  style={{...s.dropzone,...(dragging?s.dropzoneA:{})}}
                  onDragOver={e=>{e.preventDefault();setDragging(true);}}
                  onDragLeave={()=>setDragging(false)}
                  onDrop={onDrop}
                  onClick={()=>{ const i=document.createElement("input"); i.type="file"; i.accept=".obj"; i.onchange=e=>handleFile(e.target.files?.[0]); i.click(); }}
                >
                  {dragging ? "Suelta aquí" : "Arrastra un .obj o haz clic"}
                </div>
              </div>
              <div style={{fontSize:"10px",color:"#3a4060",lineHeight:"1.5"}}>
                Compatible con archivos generados por fxcc_to_3d.py — los materiales use_V, use_C, etc. se detectan automáticamente.
              </div>
            </>)}

            <div style={{flex:1}}/>
            <div style={s.sep}/>

            <div>
              <span style={s.label}>Descargar modelo</span>
              <div style={s.radioRow}>
                {[["obj","OBJ + MTL"],["gltf","glTF 2.0"]].map(([k,lbl])=>(
                  <label key={k} style={{...s.radio,...(format===k?s.radioA:{})}}>
                    <input type="radio" checked={format===k} onChange={()=>setFormat(k)} style={{accentColor:"#e87a28"}}/>
                    {lbl}
                  </label>
                ))}
              </div>
              <button style={{...s.btnSec,marginTop:"8px"}} onClick={handleDownload} disabled={!bdata}>
                ↓  Exportar {format.toUpperCase()}
              </button>
            </div>

          </div>

          <div style={s.statusBar}>{statusContent}</div>
        </div>

        {/* ── VIEWPORT ── */}
        <div
          ref={mountRef}
          style={s.viewport}
          onMouseDown={onMouseDown}
          onMouseMove={onMouseMove}
          onMouseUp={onMouseUp}
          onMouseLeave={onMouseUp}
          onWheel={onWheel}
        >
          <div style={s.corner}>UTM · INSPIRE WFS · Catastro España</div>
        </div>

      </div>
    </div>
  );
}
