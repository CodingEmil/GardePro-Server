import uvicorn

# The short shutdown limit ends open live-status streams, which would otherwise never finish
uvicorn.run("gardepro.api:app", host="0.0.0.0", port=5000, access_log=False, timeout_graceful_shutdown=3)
