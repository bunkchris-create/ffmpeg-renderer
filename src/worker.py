#!/usr/bin/env python3
"""Portable FFmpeg episode renderer for Bunk Entertainment."""
from __future__ import annotations
import argparse,json,shutil,subprocess,sys
from pathlib import Path
PROFILES={"landscape":(1920,1080,"6000k"),"short":(1080,1920,"4500k"),"square":(1080,1080,"4500k")}
def run(cmd):
    p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    if p.returncode: raise RuntimeError(p.stderr[-4000:])
    return p.stdout
def probe(p):
    return json.loads(run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(p)]))
def render(m):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"): raise RuntimeError("ffmpeg and ffprobe are required")
    src=Path(m["input"]).expanduser().resolve(); out=Path(m["output"]).expanduser().resolve()
    if not src.is_file(): raise FileNotFoundError(src)
    profile=m.get("profile","landscape")
    if profile not in PROFILES: raise ValueError("profile must be landscape, short, or square")
    w,h,vbit=PROFILES[profile]; info=probe(src); streams=info.get("streams",[])
    if not any(s.get("codec_type")=="video" for s in streams): raise ValueError("input has no video")
    has_audio=any(s.get("codec_type")=="audio" for s in streams)
    audio=Path(m["audio"]).expanduser().resolve() if m.get("audio") else None
    if audio and not audio.is_file(): raise FileNotFoundError(audio)
    if audio: has_audio=True
    out.parent.mkdir(parents=True,exist_ok=True)
    vf=f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30,format=yuv420p"
    if m.get("subtitles"):
        sub=Path(m["subtitles"]).expanduser().resolve()
        if not sub.is_file(): raise FileNotFoundError(sub)
        vf+=",subtitles='"+str(sub).replace("\\","\\\\").replace(":","\\:").replace("'","\\'")+"'"
    cmd=["ffmpeg","-hide_banner","-y","-i",str(src)]
    if audio: cmd += ["-i",str(audio)]
    cmd += ["-vf",vf,"-c:v","libx264","-preset",m.get("preset","veryfast"),"-b:v",vbit,"-maxrate",vbit,"-bufsize",str(int(vbit[:-1])*2)+"k","-movflags","+faststart"]
    if audio: cmd += ["-map","0:v:0","-map","1:a:0","-shortest","-c:a","aac","-b:a","192k"]
    elif has_audio: cmd += ["-map","0:v:0","-map","0:a:0?","-c:a","aac","-b:a","192k"]
    else: cmd += ["-map","0:v:0","-an"]
    cmd += ["-metadata","title="+m.get("title",out.stem),"-metadata","comment=Bunk Entertainment FFmpeg renderer",str(out)]
    run(cmd); result=probe(out); ss=result.get("streams",[]); v=next((s for s in ss if s.get("codec_type")=="video"),None); a=next((s for s in ss if s.get("codec_type")=="audio"),None); duration=float(result.get("format",{}).get("duration",0))
    checks={"file_exists":out.is_file() and out.stat().st_size>0,"video_stream":v is not None,"expected_dimensions":bool(v and v.get("width")==w and v.get("height")==h),"h264_video":bool(v and v.get("codec_name")=="h264"),"audio_stream":a is not None if has_audio else True,"aac_audio":a.get("codec_name")=="aac" if a else not has_audio,"duration_positive":duration>0}
    report={"status":"passed" if all(checks.values()) else "failed","output":str(out),"bytes":out.stat().st_size,"duration_seconds":round(duration,3),"profile":profile,"expected":{"width":w,"height":h},"actual":{"width":v.get("width") if v else None,"height":v.get("height") if v else None,"video_codec":v.get("codec_name") if v else None,"audio_codec":a.get("codec_name") if a else None},"checks":checks}
    rp=Path(m.get("qc_report",str(out)+".qc.json")); rp.parent.mkdir(parents=True,exist_ok=True); rp.write_text(json.dumps(report,indent=2)+"\n")
    if report["status"]!="passed": raise RuntimeError("QC failed; inspect "+str(rp))
    return report
def main():
    p=argparse.ArgumentParser(); p.add_argument("manifest"); a=p.parse_args()
    try:
        r=render(json.loads(Path(a.manifest).read_text())); print(json.dumps(r,indent=2)); return 0
    except Exception as e: print("RENDER FAILED:",e,file=sys.stderr); return 1
if __name__=="__main__": raise SystemExit(main())
