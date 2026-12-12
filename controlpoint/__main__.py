import os

import uvicorn
from dotenv import load_dotenv

load_dotenv()

uvicorn.run(
    "controlpoint.app:app",
    host=os.getenv("CONTROLPOINT_HOST", "127.0.0.1"),
    port=int(os.getenv("CONTROLPOINT_PORT", "8765")),
)
