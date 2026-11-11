# Text embedding setup

The FastEmbed Python dependency is installed with Protea. If neither `--model-dir`
nor `PROTEA_EMBEDDING_DIR` is specified, Protea downloads BAAI/bge-small-en-v1.5
via FastEmbed into a persistent cache on first construction/startup. CPU inference
remains local; text is not sent to a remote embedding API.

Cache precedence: Python `cache_dir`, `PROTEA_EMBEDDING_CACHE`, then
`~/.cache/protea/embeddings`. Installation is serialized across processes and
published only after required files are present. A SHA-256 manifest pins the
local bytes and contributes to archive embedding identity. Existing explicit
model directories still require their manifest and are never silently replaced.
A corrupt cached model fails validation instead of being automatically replaced.
The manifest detects later changes; it is not an independent publisher signature.

`HF_HUB_OFFLINE=1` or `PROTEA_OFFLINE=1` disables network downloads and requires
cached model files. The server no longer forces offline mode. Use a proxy or
prepopulate the cache if the machine cannot reach Hugging Face. Startup performs
an actual embedding check before serving. Existing archives reject an incompatible
model fingerprint: keep the original verified model directory for those archives.
