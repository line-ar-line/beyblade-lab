import { Box3, Euler, Matrix3, Matrix4, Vector3 } from 'three';
import type { AssemblyConfig, Catalog, MeshData, PartDefinition, PhysicalTop, Role, Transform, Vec2, Vec3 } from '../types.ts';
import { AS3047_PAIR, ROLES } from '../types.ts';
import { importStep, validateFile } from './import-step.ts';

const DEG = Math.PI / 180;
const meshCache = new Map<string, Promise<MeshData>>();
const DB_NAME = 'spin-lab-parts-v1';
function database(): Promise<IDBDatabase> {
  return new Promise((resolve,reject)=>{
    const request=indexedDB.open(DB_NAME,1);
    request.onupgradeneeded=()=>request.result.createObjectStore('parts',{keyPath:'id'});
    request.onsuccess=()=>resolve(request.result);
    request.onerror=()=>reject(new Error('本地模型存储暂时不可用。'));
  });
}
async function readCustom(id?:string): Promise<{id:string;definition:PartDefinition;mesh:MeshData}[]> {
  const db=await database();
  try{return await new Promise((resolve,reject)=>{
    const request=id?db.transaction('parts').objectStore('parts').get(id):db.transaction('parts').objectStore('parts').getAll();
    request.onsuccess=()=>resolve(id?(request.result?[request.result]:[]):request.result);
    request.onerror=()=>reject(request.error);
  });}finally{db.close();}
}
export async function loadCustomParts(){return (await readCustom()).map(row=>row.definition);}
export async function deleteCustomPart(id:string):Promise<void>{
  if(!id.startsWith('custom-'))throw new Error('只能删除本地导入的零件，内置零件会保留。');
  const db=await database();
  try{await new Promise<void>((resolve,reject)=>{
    const transaction=db.transaction('parts','readwrite');transaction.objectStore('parts').delete(id);
    transaction.oncomplete=()=>resolve();transaction.onerror=()=>reject(transaction.error);
    transaction.onabort=()=>reject(transaction.error||new Error('删除导入零件未完成。'));
  });}finally{db.close();}
  meshCache.delete(id);
}
export async function loadCatalog():Promise<Catalog>{
  const response=await fetch(`${import.meta.env.BASE_URL}catalog.json`);
  if(!response.ok)throw new Error('零件目录加载失败，请运行本地启动程序。');
  return response.json();
}
export function loadMesh(part:PartDefinition):Promise<MeshData>{
  let promise=meshCache.get(part.id);
  if(!promise){
    promise=part.custom?readCustom(part.id).then(rows=>{if(!rows[0])throw new Error(`找不到本地模型：${part.name}`);return rows[0].mesh;}):fetch(part.meshUrl).then(async r=>{if(!r.ok)throw new Error(`无法读取模型：${part.name}`);return r.json();});
    meshCache.set(part.id,promise);
    promise.catch(()=>meshCache.delete(part.id));
  }
  return promise;
}
export function createConfig(parts: PartDefinition[], name: string, ringId = 'p2-baseline'): AssemblyConfig {
  const selections = {} as Record<Role, string>;
  const transforms = {} as Record<Role, Transform>;
  const visible = {} as Record<Role, boolean>;
  const defaults = {
    body: 'p1-baseline', cap: 'p3-baseline', lock: 'p5-baseline',
    tip: parts.some(p => p.id === 'p4-tip-small-ball') ? 'p4-tip-small-ball' : 'p4-baseline',
    ring: ringId === 'p2-as3047' ? 'p2-as3047-grooved' : ringId,
    weight: '',
  };
  for (const { id } of ROLES) {
    const part = parts.find(p => p.id === defaults[id]) || parts.find(p => p.role === id && !p.historical);
    selections[id] = id === 'weight' ? '' : part?.id || '';
    transforms[id] = structuredClone(part?.defaultTransform || { position: [0,0,0], rotation: [0,0,0] });
    visible[id] = true;
  }
  transforms.weight = transforms.ring;
  if (parts.find(p => p.id === selections.ring)?.originalRingId && parts.some(p => p.id === AS3047_PAIR)) {
    selections.weight = AS3047_PAIR;
  }
  return { name, selections, transforms, visible, density: 1.24 };
}

export function slottedRing(parts: PartDefinition[], ringId: string) {
  return parts.find(p => p.originalRingId && (p.id === ringId || p.originalRingId === ringId));
}

export function installPart(config: AssemblyConfig, part: PartDefinition, parts: PartDefinition[], withWeight?: boolean) {
  const { selections, transforms, visible } = config;
  if (part.role === 'weight') {
    const shell = slottedRing(parts, selections.ring);
    if (!shell || part.id !== AS3047_PAIR) throw new Error('请先选择带 AS3047 双片槽的战斗环。');
    selections.ring = shell.id;
    selections.weight = part.id;
    visible.ring = visible.weight = true;
    transforms.weight = transforms.ring;
    return;
  }
  if (part.role === 'ring') {
    const wasSlotted = parts.find(p => p.id === selections.ring)?.originalRingId;
    const installPair = withWeight ?? (!wasSlotted || Boolean(selections.weight));
    selections.weight = part.originalRingId && installPair ? AS3047_PAIR : '';
    visible.weight = true;
  }
  selections[part.role] = part.id;
  transforms[part.role] = structuredClone(part.defaultTransform);
  transforms.weight = transforms.ring;
  visible[part.role] = true;
}

export function cadMassG(part: PartDefinition, printDensity: number) {
  return part.volumeMm3 * (part.densityGcm3 ?? printDensity) / 1000;
}

function partMatrix(transform:Transform){return new Matrix4().makeRotationFromEuler(new Euler(...transform.rotation.map(r=>r*DEG) as Vec3,'XYZ')).setPosition(...transform.position);}
function partBounds(part:PartDefinition):[Vec3,Vec3]{
  // Older locally saved imports predate source bounds; retain their normalized datum.
  return part.bounds||[[-part.dimensions[0]/2,-part.dimensions[1]/2,0],[part.dimensions[0]/2,part.dimensions[1]/2,part.dimensions[2]]];
}
export function assemblyMetrics(config:AssemblyConfig,parts:PartDefinition[]){
  const lookup=new Map(parts.map(p=>[p.id,p]));
  let massG=0,inertia=0,radiusMm=0;const bounds=new Box3();
  const density=Math.max(.05,Math.min(25,Number(config.density)||1.24));
  for(const {id:role} of ROLES){
    const part=lookup.get(config.selections[role]);if(!part)continue;
    if (part.role !== role) continue;
    if (role === 'weight' && (part.id !== AS3047_PAIR || !lookup.get(config.selections.ring)?.originalRingId)) continue;
    const transform=config.transforms[role === 'weight' ? 'ring' : role]||part.defaultTransform;
    const matrix=partMatrix(transform),center=new Vector3(...part.centerOfMass).applyMatrix4(matrix);
    const measuredMass=config.massOverridesG?.[part.id];
    const calculatedMassG = cadMassG(part, density);
    const mass=(typeof measuredMass==='number'&&Number.isFinite(measuredMass)&&measuredMass>=.05&&measuredMass<=1000?measuredMass:calculatedMassG)/1000;
    massG+=mass*1000;
    let izz=part.inertiaZMm5;
    const tensor = part.inertiaTensorMm5;
    if(tensor){
      const rot=new Matrix3().setFromMatrix4(matrix).elements;
      const z=[rot[2],rot[5],rot[8]];
      izz=0;for(let i=0;i<3;i++)for(let j=0;j<3;j++)izz+=z[i]*tensor[i][j]*z[j];
    }
    const specificIzz = izz / part.volumeMm3;
    inertia+=mass*(specificIzz+center.x*center.x+center.y*center.y)*1e-6;
    const [lo,hi]=partBounds(part);let boxRadius=0;
    for(const x of [lo[0],hi[0]])for(const y of [lo[1],hi[1]])for(const z of [lo[2],hi[2]]){
      const corner=new Vector3(x,y,z).applyMatrix4(matrix);
      bounds.expandByPoint(corner);boxRadius=Math.max(boxRadius,Math.hypot(corner.x,corner.y));
    }
    // Both bounds enclose the transformed part. The cylinder bound avoids turning
    // an upright circular ring's square bbox diagonal into an inflated radius.
    const cylinderRadius=part.radiusMm+Math.max(...[lo[2],hi[2]].map(z=>{
      const axis=new Vector3(0,0,z).applyMatrix4(matrix);return Math.hypot(axis.x,axis.y);
    }));
    radiusMm=Math.max(radiusMm,Math.min(boxRadius,cylinderRadius));
  }
  return {massG,inertia:Math.max(inertia,1e-9),radiusMm,heightMm:bounds.isEmpty()?0:bounds.max.z-bounds.min.z};
}
export function physicalTop(config:AssemblyConfig,parts:PartDefinition[]):PhysicalTop{
  const metrics=assemblyMetrics(config,parts),ring=parts.find(p=>p.id===config.selections.ring);
  const transform=config.transforms.ring||{position:[0,0,0],rotation:[0,0,0]};
  let hull:Vec2[];
  if(ring){
    const matrix=partMatrix(transform),[lo,hi]=partBounds(ring),projected:Vec2[]=[];
    for(const [x,y] of ring.hull)for(const z of [lo[2],hi[2]]){
      const point=new Vector3(x,y,z).applyMatrix4(matrix);projected.push([point.x*.001,point.y*.001]);
    }
    hull=convexHull(projected);
  }else hull=Array.from({length:32},(_,i)=>[Math.cos(i*Math.PI/16)*.028,Math.sin(i*Math.PI/16)*.028] as Vec2);
  const radius=Math.max(metrics.radiusMm/1000,...hull.map(([x,y])=>Math.hypot(x,y)));
  return {mass:Math.max(metrics.massG/1000,.001),inertia:metrics.inertia,radius,hull,height:metrics.heightMm/1000};
}
export function convexHull(points:Vec2[]):Vec2[]{
  const sorted=points.slice().sort((a,b)=>a[0]-b[0]||a[1]-b[1]).filter((p,i,array)=>!i||p[0]!==array[i-1][0]||p[1]!==array[i-1][1]);
  if(sorted.length<=2)return sorted;
  const cross=(a:Vec2,b:Vec2,c:Vec2)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  const lower:Vec2[]=[],upper:Vec2[]=[];
  for(const p of sorted){while(lower.length>=2&&cross(lower.at(-2)!,lower.at(-1)!,p)<=0)lower.pop();lower.push(p);}
  for(const p of sorted.reverse()){while(upper.length>=2&&cross(upper.at(-2)!,upper.at(-1)!,p)<=0)upper.pop();upper.push(p);}
  return lower.slice(0,-1).concat(upper.slice(0,-1));
}

export interface MeshMassProperties {
  volumeMm3:number; centerOfMass:Vec3; inertiaZMm5:number; inertiaTensorMm5:number[][];
  estimated:boolean; closed:boolean; note:string;
}

/** Signed tetrahedral volume moments, shifted to the actual mesh COM. */
export function meshMassProperties(mesh:MeshData):MeshMassProperties{
  const {positions,indices}=mesh;
  if(!positions.length||positions.length%3||indices.length%3||positions.some(v=>!Number.isFinite(v))||indices.some(i=>!Number.isInteger(i)||i<0||i>=positions.length/3))throw new Error('网格坐标或三角索引无效。');
  const box=new Box3();for(let i=0;i<positions.length;i+=3)box.expandByPoint(new Vector3(positions[i],positions[i+1],positions[i+2]));
  const reference=box.getCenter(new Vector3()),size=box.getSize(new Vector3());
  const scale=Math.max(size.x,size.y,size.z,1e-3),weldTolerance=Math.max(scale*1e-7,1e-7);
  const vertexIds:number[]=[],exactVertices=new Map<string,number>();
  const cells=new Map<string,{id:number;point:Vec3}[]>();let nextVertex=0;
  for(let i=0;i<positions.length;i+=3){
    const point:Vec3=[positions[i]-reference.x,positions[i+1]-reference.y,positions[i+2]-reference.z];
    const exactKey=point.join(',');let id=exactVertices.get(exactKey);
    if(id===undefined){
      const cell=point.map(v=>Math.floor(v/weldTolerance));
      // Neighbouring cells avoid splitting one seam merely because two nearly
      // identical vertices straddle a quantization boundary.
      search:for(let x=-1;x<=1;x++)for(let y=-1;y<=1;y++)for(let z=-1;z<=1;z++){
        for(const candidate of cells.get(`${cell[0]+x},${cell[1]+y},${cell[2]+z}`)||[]){
          if(point.reduce((sum,v,axis)=>sum+(v-candidate.point[axis])**2,0)<=weldTolerance**2){id=candidate.id;break search;}
        }
      }
      if(id===undefined){
        id=nextVertex++;const key=cell.join(','),bucket=cells.get(key)||[];
        bucket.push({id,point});cells.set(key,bucket);
      }
      exactVertices.set(exactKey,id);
    }
    vertexIds.push(id);
  }
  const edges=new Map<string,{count:number;orientation:number}>();
  const first=[0,0,0],second=Array.from({length:3},()=>[0,0,0]);let signedVolume=0,triangles=0;
  for(let i=0;i<indices.length;i+=3){
    const ids=[indices[i],indices[i+1],indices[i+2]],wids=ids.map(id=>vertexIds[id]);
    if(new Set(wids).size<3)continue;
    const vertices=ids.map(id=>[positions[id*3]-reference.x,positions[id*3+1]-reference.y,positions[id*3+2]-reference.z]);
    const [a,b,c]=vertices;
    const cross=[b[1]*c[2]-b[2]*c[1],b[2]*c[0]-b[0]*c[2],b[0]*c[1]-b[1]*c[0]];
    const volume=(a[0]*cross[0]+a[1]*cross[1]+a[2]*cross[2])/6;
    signedVolume+=volume;triangles++;
    const sum=[a[0]+b[0]+c[0],a[1]+b[1]+c[1],a[2]+b[2]+c[2]];
    for(let j=0;j<3;j++){
      first[j]+=volume*sum[j]/4;
      for(let k=0;k<3;k++){
        const diagonal=a[j]*a[k]+b[j]*b[k]+c[j]*c[k];
        second[j][k]+=volume*(sum[j]*sum[k]+diagonal)/20;
      }
      const from=wids[j],to=wids[(j+1)%3],key=from<to?`${from}:${to}`:`${to}:${from}`;
      const edge=edges.get(key)||{count:0,orientation:0};edge.count++;edge.orientation+=from<to?1:-1;edges.set(key,edge);
    }
  }
  const closed=triangles>=4&&edges.size>0&&[...edges.values()].every(edge=>edge.count===2&&edge.orientation===0);
  const volume=Math.abs(signedVolume);
  if(closed&&volume>scale**3*1e-12){
    const sign=Math.sign(signedVolume),localCenter=first.map(v=>v/signedVolume);
    const trace=second[0][0]+second[1][1]+second[2][2];
    const lengthSquared=localCenter.reduce((sum,v)=>sum+v*v,0);
    const tensor=second.map((row,j)=>row.map((value,k)=>sign*((j===k?trace:0)-value)-volume*((j===k?lengthSquared:0)-localCenter[j]*localCenter[k])));
    if(tensor.every((row,j)=>row.every(Number.isFinite)&&row[j]>0)){
      return {volumeMm3:volume,centerOfMass:[reference.x+localCenter[0],reference.y+localCenter[1],reference.z+localCenter[2]],inertiaZMm5:tensor[2][2],inertiaTensorMm5:tensor,estimated:false,closed:true,note:'由一致闭合三角网格的有向四面体积分计算体积、真实质心与绕质心惯量。'};
    }
  }
  // A nonclosed surface does not define a trustworthy signed volume. Keep that
  // distinction in persisted metadata instead of inventing a partial fill ratio.
  const dimensions=[size.x,size.y,size.z].map(v=>Math.max(v,1e-3));
  const estimate=dimensions[0]*dimensions[1]*dimensions[2];
  const tensor=dimensions.map((_,j)=>dimensions.map((__,k)=>j===k?estimate*(dimensions[(j+1)%3]**2+dimensions[(j+2)%3]**2)/12:0));
  const thin=[size.x,size.y,size.z].some(v=>v<1e-3)?'；零厚方向按0.001 mm估算厚度':'';
  return {volumeMm3:estimate,centerOfMass:reference.toArray() as Vec3,inertiaZMm5:tensor[2][2],inertiaTensorMm5:tensor,estimated:true,closed,note:`${closed?'网格体积或惯量无效':'网格未形成一致闭合边界'}，体积与惯量采用均匀实心外包盒估算${thin}。`};
}
export async function importPart(file:File,role:Exclude<Role, 'weight'>,onPhase:(message:string)=>void):Promise<PartDefinition>{
  const isStep=/\.(step|stp)$/i.test(file.name);
  if(!isStep&&!/\.stl$/i.test(file.name))throw new Error('请选择 STEP、STP 或 STL 文件。');
  if(file.size===0||file.size>100*1024*1024)throw new Error('请选择 100 MB 以内的非空模型文件。');
  const positions:number[]=[],indices:number[]=[];
  if(isStep){
    const message=validateFile(file);if(message)throw new Error(message);
    const model=await importStep(await file.arrayBuffer(),'balanced',onPhase,new AbortController().signal);
    for(const part of model.parts){const offset=positions.length/3;for(const p of part.positions)positions.push(p);for(const i of part.indices)indices.push(i+offset);}
  }else{
    onPhase('正在读取 STL 网格…');
    const {STLLoader}=await import('three/addons/loaders/STLLoader.js');
    const geometry=new STLLoader().parse(await file.arrayBuffer());
    const array=geometry.getAttribute('position').array;
    for(const p of array)positions.push(p);for(let i=0;i<array.length/3;i++)indices.push(i);geometry.dispose();
  }
  if(!positions.length||positions.some(x=>!Number.isFinite(x)))throw new Error('模型中没有有效几何。');
  const bounds=new Box3();for(let i=0;i<positions.length;i+=3)bounds.expandByPoint(new Vector3(positions[i],positions[i+1],positions[i+2]));
  const size=bounds.getSize(new Vector3());if(Math.max(size.x,size.y,size.z)>5000)throw new Error('模型尺寸超过 5 米，请先确认单位为毫米。');
  // Normalize user imports to a centered shaft and a bottom datum. Transform remains editable.
  const center=bounds.getCenter(new Vector3());
  for(let i=0;i<positions.length;i+=3){positions[i]-=center.x;positions[i+1]-=center.y;positions[i+2]-=bounds.min.z;}
  const projected:Vec2[]=[];let radius=0;
  for(let i=0;i<positions.length;i+=3){radius=Math.max(radius,Math.hypot(positions[i],positions[i+1]));projected.push([positions[i],positions[i+1]]);}
  const properties=meshMassProperties({positions,indices});
  let hull=convexHull(projected);if(hull.length>48)hull=convexHull(hull.filter((_,i)=>i%Math.ceil(hull.length/48)===0));
  const partNumber={body:1,ring:2,cap:3,tip:4,lock:5}[role];
  const defaults:Record<Exclude<Role, 'weight'>,Transform>={body:{position:[0,0,0],rotation:[0,0,0]},ring:{position:[0,0,11.8],rotation:[0,0,0]},cap:{position:[0,0,23.9],rotation:[180,0,90]},tip:{position:[0,0,-6],rotation:[0,0,0]},lock:{position:[0,0,17.4],rotation:[0,0,0]}};
  const id=`custom-${crypto.randomUUID()}`;
  const definition:PartDefinition={id,name:file.name.replace(/\.[^.]+$/,''),code:'自定义',role,partNumber,family:properties.estimated?'本地导入 · 物性估算':'本地导入',historical:false,meshUrl:`custom:${id}`,stepUrl:'',dimensions:[size.x,size.y,size.z],bounds:[[-size.x/2,-size.y/2,0],[size.x/2,size.y/2,size.z]],volumeMm3:properties.volumeMm3,inertiaZMm5:properties.inertiaZMm5,inertiaTensorMm5:properties.inertiaTensorMm5,centerOfMass:properties.centerOfMass,geometryEstimated:properties.estimated,geometryNote:properties.note,radiusMm:radius,hull,color:'#b3bac9',defaultTransform:defaults[role],custom:true};
  const mesh={positions,indices};
  const db=await database();
  try{await new Promise<void>((resolve,reject)=>{const tx=db.transaction('parts','readwrite');tx.objectStore('parts').put({id,definition,mesh});tx.oncomplete=()=>resolve();tx.onerror=()=>reject(tx.error);});}finally{db.close();}
  meshCache.set(id,Promise.resolve(mesh));onPhase(properties.estimated?`已加入本地零件库；${properties.note}`:'已加入本地零件库');return definition;
}
