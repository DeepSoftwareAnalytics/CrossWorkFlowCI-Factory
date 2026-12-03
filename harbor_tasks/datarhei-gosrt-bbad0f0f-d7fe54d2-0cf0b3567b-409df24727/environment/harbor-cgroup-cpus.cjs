const fs=require('node:fs'),os=require('node:os');
try{let q='',p='';
if(fs.existsSync('/sys/fs/cgroup/cpu.max')){[q,p]=fs.readFileSync('/sys/fs/cgroup/cpu.max','utf8').trim().split(/\s+/);}
else if(fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')){q=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us','utf8').trim();p=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us','utf8').trim();}
if(/^[1-9]\d*$/.test(q)&&/^[1-9]\d*$/.test(p)){const lim=Math.max(1,Math.ceil(Number(q)/Number(p)));
const orig=os.cpus.bind(os);os.cpus=()=>{const c=orig();return c.length>lim?c.slice(0,lim):c;};
if(typeof os.availableParallelism==='function'){const op=os.availableParallelism.bind(os);os.availableParallelism=()=>Math.min(op(),lim);}}}
catch{}
