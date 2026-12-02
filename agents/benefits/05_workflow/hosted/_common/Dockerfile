FROM python:3.12-slim

WORKDIR /app

COPY . user_agent/
WORKDIR /app/user_agent

# constraints.txt pins every package to the last build that ran successfully.
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# ResponsesHostServer serves the Responses protocol on 8088, the port the
# Foundry hosting runtime invokes.
EXPOSE 8088

CMD ["python", "main.py"]
