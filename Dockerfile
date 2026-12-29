FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .
EXPOSE 8787
# Bind to all interfaces inside the container; publish the port only where you trust the network.
CMD ["agec-serve", "--host", "0.0.0.0", "--port", "8787"]
