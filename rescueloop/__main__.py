import os
from pathlib import Path
import uvicorn
env=Path(".env")
if env.exists():
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#") and "=" in line:
            k,v=line.split("=",1);os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))
uvicorn.run("rescueloop.main:app",host="0.0.0.0",port=int(os.getenv("PORT","8080")),workers=1,access_log=False,log_level="warning")

