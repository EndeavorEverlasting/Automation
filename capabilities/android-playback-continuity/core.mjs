function plan(mode, {pip="unknown",background="unknown"}={}){
  if(!["pip","hidden","screen-off"].includes(mode)) throw new Error("Unknown playback mode");
  if(!["enabled","disabled","unknown"].includes(pip)||!["enabled","disabled","unknown"].includes(background)) throw new Error("Invalid capability observation");
  const need=mode==="pip"?pip:background;
  if(need!=="enabled") return {mode,status:"CONFIGURATION_REQUIRED",reason:need==="unknown"?"CAPABILITY_UNVERIFIED":"CAPABILITY_DISABLED",next:mode==="pip"?"Verify Android and YouTube picture-in-picture settings and content eligibility.":"Verify official YouTube background playback availability and enable it in the app."};
  if(mode==="hidden"&&pip!=="disabled") return {mode,status:"USER_TRANSITION_REQUIRED",next:"If YouTube is foregrounded, go Home first. If a PiP window appears, dismiss it using the official controls; then verify audio continues."};
  return {mode,status:"READY",action:mode==="screen-off"?"sleep":"home",next:"Observe playback after the transition; readiness does not prove playback."};
}

function packageVersion(raw){
  const matches=[...raw.matchAll(/^\s*versionName=(\S+)\s*$/gm)].map(m=>m[1]);
  const unique=[...new Set(matches)];
  return unique.length===1?unique[0]:null;
}

function sessionState(raw){
  const lines=raw.split(/\r?\n/), hits=[];
  for(let i=0;i<lines.length;i++){
    const match=lines[i].match(/^(\s*)package=com\.google\.android\.youtube\s*$/);
    if(!match) continue;
    const indent=match[1].length, fields={};
    for(let j=i+1;j<lines.length;j++){
      const line=lines[j]; if(!line.trim()) continue;
      const m=line.match(/^(\s*)(.*)$/);
      if(m[1].length<indent||/^package=/.test(m[2])) break;
      if(m[1].length!==indent) continue;
      if(/^active=/.test(m[2])) fields.active=m[2]==="active=true";
      const st=m[2].match(/^state=PlaybackState\s*\{state=(?:(\d+)|([A-Z_]+)\((\d+)\)),\s*position=(-?\d+),/);
      if(st){
        const code=Number(st[1] ?? st[3]);
        const names=["NONE","STOPPED","PAUSED","PLAYING","FAST_FORWARDING","REWINDING","BUFFERING","ERROR","CONNECTING","SKIPPING_TO_PREVIOUS","SKIPPING_TO_NEXT","SKIPPING_TO_QUEUE_ITEM"];
        if(!names[code] || (st[2] && st[2]!==names[code])) continue;
        fields.state=code;
        fields.positionMs=Number(st[4]);
      }
    }
    hits.push(fields);
  }
  if(hits.length!==1||hits[0].active!==true||!Number.isSafeInteger(hits[0].state)) return {state:"UNKNOWN",positionMs:null};
  return {state: hits[0].state===3?"PLAYING":hits[0].state===2?"PAUSED":"OTHER",positionMs:Number.isSafeInteger(hits[0].positionMs)&&hits[0].positionMs>=0?hits[0].positionMs:null};
}

function foreground(raw){
  const matches=[...raw.matchAll(/^\s*(?:topResumedActivity|mResumedActivity)\s*[:=]\s*ActivityRecord\{[^\n]*?\bu\d+\s+([A-Za-z0-9_.]+)\/[^\s}]+/gm)].map(m=>m[1]);
  return matches.length>0&&matches.every(p=>p==="com.google.android.youtube");
}

function videoId(value){
  if(typeof value!=="string"||!/^[A-Za-z0-9_-]{11}$/.test(value)) throw new Error("Supply an 11-character YouTube video ID, not a URL");
  return value;
}

function receipt(mode,before,after,visual){
  if(!["pip","hidden","screen-off"].includes(mode)) throw new Error("Unknown playback mode");
  const sameVersion=typeof before.version==="string"&&before.version.length>0&&before.version===after.version;
  const sameState=before.state==="PLAYING"&&after.state==="PLAYING";
  const progressing=Number.isSafeInteger(before.positionMs)&&Number.isSafeInteger(after.positionMs)&&after.positionMs>before.positionMs;
  return {schema:"automation.android-playback-continuity/v1",mode,providerVersion:after.version??null,mediaSession:sameState?"PLAYING_REPORTED":"UNCONFIRMED",positionAdvanced:progressing,status:!sameVersion?"REPROBE_REQUIRED":sameState&&progressing&&visual===mode?"USER_OBSERVED_CONTINUITY":"UNVERIFIED",proofCeiling:"MediaSession state and position plus explicit user observation; not independent audio or same-video proof."};
}

export { plan, packageVersion, sessionState, foreground, videoId, receipt };
