# Chatbot

--------------------------------------------------------------------------------

## About

The `chatbot` app connects Simmate to a large language model (LLM) using [LangChain](https://www.langchain.com/). It provides an agent with chemistry tools (e.g. looking up CAS numbers) and a table for storing chat history.

--------------------------------------------------------------------------------

## Installation

1. Add `chatbot` to the list of installed Simmate apps with:
``` bash
simmate config add chatbot
```

2. Install the chatbot dependencies in the same environment as Simmate:
``` bash
uv pip install "simmate[chatbot]"
```

3. Configure your LLM provider in `~/simmate/settings.yaml`. The supported providers are `Anthropic`, `OpenAI` (via Azure), `Google-GenAI`, and `Ollama`. Any other keys are passed directly to the LLM client.
``` yaml
chatbot:
    provider: "Google-GenAI"
    model: "gemini-2.5-flash-lite"
    api_key: a1b2c3d4....
    temperature: 0
```

For `Anthropic`, leave out `temperature` because newer Claude models reject it.
``` yaml
chatbot:
    provider: "Anthropic"
    model: "claude-opus-5-6"
    api_key: a1b2c3d4....
```

For `Ollama`, requests go to [Ollama's cloud](https://ollama.com) by default. To use a local server instead, set `base_url` to `http://localhost:11434/v1` and `api_key` to any string.
``` yaml
chatbot:
    provider: "Ollama"
    model: "gpt-oss:120b"
    api_key: a1b2c3d4....
    temperature: 0
```

4. Update your database to include custom tables from the app:
``` shell
simmate database update
```

--------------------------------------------------------------------------------

## Basic Use

``` python
from simmate.apps.chatbot.agent import get_agent

agent = get_agent()
agent.invoke(
    {"messages": [{"role": "user", "content": "What is the CAS for aluminum oxide?"}]}
)
```

--------------------------------------------------------------------------------
