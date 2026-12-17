# The Exposure service, stage 3. Standard library only: nothing is fetched at run time.
FROM python:3.12-slim
WORKDIR /app
COPY service ./service
RUN python -m compileall -q service && mkdir -p /data
ENV PORT=8080 DATA_DIR=/data PLANNER=best PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "-m", "service"]
