
# Deployment instructions

## Introduction

Once your model has successfully been fine-tuned, it is ready for deployment.

Note that the following instructions have been tested on a cloud VM with an NVIDIA GPU (i.e. AWS EC2 g6e.xlarge).

## Setup

Extract the files from the model tarball in the same directory you are planning to work in. You should see the following files:
```
├── model-adapter/
├── model_client.py
├── README.md
```

To get started, we recommend setting up a fresh environment.

Run the following to create and activate a virtual environment:
```bash
 python -m venv serve
 source serve/bin/activate
```


## vLLM

Install vLLM and OpenAI using pip:
```bash
pip install vllm openai
```

To start the server, run:
```bash
vllm serve Qwen/Qwen3.5-4B --served-model-name base --enable-lora --lora-modules model=model-adapter --max-lora-rank 64 --dtype bfloat16 --trust-remote-code --enable-auto-tool-choice --tool-call-parser qwen3_xml --reasoning-parser qwen3
```

The command serves the base model, downloaded from Hugging Face, under the name `base` and the fine-tuned LoRA adapter in `model-adapter/` under the name `model`. The client below talks to `model`.

When running the server using `vllm serve`, the process does not run in the background so you will need to use another terminal session to invoke the model.

You can use the python script (`model_client.py`) to invoke the model, passing in your own conversation as a JSON list of role/content messages. The conversation starts with the system message the model was trained with, sent exactly as it appears in your training data (`DEFAULT_CONVERSATION` in the script shows one; with a fixed system prompt every row carries the same one). The script sends the conversation as it is and adds nothing to it:
```bash
python model_client.py --conversation '[{"role": "system", "content": "SYSTEM PROMPT"}, {"role": "user", "content": "QUESTION"}]'
```

If you invoke this script without providing the `--conversation` argument, an example from your test data will be used so you can familiarize yourself with the output.

## Querying a remote endpoint

By default the client talks to a vLLM running on your own machine at `http://127.0.0.1:8000/v1`.

To query a model served somewhere else, pass `--base-url`. It takes the full OpenAI-compatible API base, including the `/v1` suffix. If the endpoint requires authentication, pass its key with `--api-key`:
```bash
python model_client.py --base-url https://<your-endpoint>/v1 --api-key <your-api-key>
```

`--conversation` works the same way against a remote endpoint as it does locally.

Always invoke the model through this script rather than hand-rolling requests: it encodes the sampling settings and template arguments the model was fine-tuned with, and the model is off-distribution without them or without the system message it was trained with.
