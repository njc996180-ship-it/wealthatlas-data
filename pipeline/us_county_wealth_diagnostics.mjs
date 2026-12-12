// Cross-source diagnostics only. Not a county-level validation of current measured wealth.
export function evaluate(m,a,h,debt,b){
const state=x=>x.slice(0,2);
const fips=x=>x.split("US").at(-1);
const aMap=new Map(a.rows.map(([g,x])=>[fips(g),x]));
const hist=new Map(h.rows.map(r=>[String(r[0]).padStart(5,"0"),r]));
const dMap=new Map(debt.rows.filter(r=>String(r[0])==="2024"&&String(r[1])==="4").map(r=>[r[2],r]));
const groups=new Map();
for(const r of m.rows){let id=fips(r[0]),s=state(id);if(!groups.has(s))groups.set(s,[]);groups.get(s).push({id,assets:r[5],debt:r[6],net:r[7],income:aMap.get(id)?.[0],hh:aMap.get(id)?.[2],hist:hist.get(id),dti:dMap.get(id)});}
const rank=a=>{const x=a.map((v,i)=>({v,i})).sort((a,b)=>a.v-b.v);const r=[];for(let i=0;i<x.length;){let j=i+1;while(j<x.length&&x[j].v===x[i].v)j++;for(let k=i;k<j;k++)r[x[k].i]=(i+j-1)/2;i=j;}return r;};
function cor(a,b){if(a.length<3)return null;const x=rank(a),y=rank(b);let mx=x.reduce((s,v)=>s+v,0)/x.length,my=y.reduce((s,v)=>s+v,0)/y.length;let num=0,vx=0,vy=0;for(let i=0;i<x.length;i++){let u=x[i]-mx,v=y[i]-my;num+=u*v;vx+=u*u;vy+=v*v;}return vx&&vy?num/Math.sqrt(vx*vy):null;}
const result=[];let matchedHistory=0,matchedDebt=0,inside=0,negativeNet=0,totalCount=0,qualifiedStateCount=0,qualifiedCountyCount=0;
for(const [s,rows] of groups){
 const hr=rows.filter(x=>Number.isFinite(x.hist?.[2])&&x.hh>0&&Number.isFinite(x.hist?.[8])&&x.hist[8]>0);
 // historical per-housing-unit comparator (NOT per-household equivalent), reduce simple size effect.
 const histCorr=cor(hr.map(x=>x.net/x.hh),hr.map(x=>x.hist[2]*1000/x.hist[8]));
 const dr=rows.filter(x=>x.income>0&&Number.isFinite(x.dti?.[3])&&Number.isFinite(x.dti?.[4]));
 const dc=cor(dr.map(x=>x.debt/x.income),dr.map(x=>(x.dti[3]+x.dti[4])/2));
 const i=dr.filter(x=>x.debt/x.income>=x.dti[3]&&x.debt/x.income<=x.dti[4]).length;
 const rse=b.states[s]?.THNETWORTH?.relativeSE??null;
 const qualified=rse!==null&&rse<=.2;
 if(qualified){qualifiedStateCount++;qualifiedCountyCount+=rows.length;}
 matchedHistory+=hr.length;matchedDebt+=dr.length;inside+=i;negativeNet+=rows.filter(x=>x.net<0).length;totalCount+=rows.length;
 result.push({state:s,counties:rows.length,stateInputRSE:rse,lowStateSamplingError:qualified,historyMatches:hr.length,historyRankCorrelation:histCorr,debtRangeMatches:dr.length,debtRankCorrelation:dc,withinPublishedRange:i});
}
const valid=(k)=>result.map(x=>x[k]).filter(Number.isFinite).sort((a,b)=>a-b);
const median=x=>x.length?x.length%2?x[(x.length-1)/2]:(x[x.length/2-1]+x[x.length/2])/2:null;
return {scope:"Exploratory diagnostics only: 2019 CountyPlus modeled historical reference is not ground truth; housing-unit vs household denominators differ; Fed 2024 ratio uses a different credit population and income definition from SIPP/ACS, interval agreement is not formal validation; FIPS overlap is not proof of boundary equivalence.",countyScenarios:totalCount,matchedHistory,matchedDebt,withinPublishedRange:inside,rangeAgreementFraction:matchedDebt?inside/matchedDebt:null,medianStateHistoryRankCorrelation:median(valid("historyRankCorrelation")),medianStateDebtRankCorrelation:median(valid("debtRankCorrelation")),negativeNet,qualifiedStateCount,qualifiedCountyCount,qualification:"state SIPP net-worth RSE <=20%; not a county uncertainty bound or production gate",states:result,productionReady:false};
}