FROM python:3.13-slim
RUN pip install --no-cache-dir "moto[server]==5.2.7"
COPY emulator.py /emulator.py
CMD ["python", "/emulator.py"]
