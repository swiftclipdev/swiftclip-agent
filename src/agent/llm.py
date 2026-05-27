"""
LLM Manager — Handles Gemma 4 26B A4B with thinking mode.

Supports:
- Local via Hugging Face Transformers (direct)
- Local via Ollama (API)
- Cloud fallback (OpenAI API)
"""

import asyncio
import json
import logging
from typing import Optional

import torch
from PIL import Image

logger = logging.getLogger("swiftclip.agent.llm")


class LLMManager:
    """Manages LLM inference — local (Transformers/Ollama) or cloud."""

    def __init__(self, config: dict):
        self.config = config.get("model", {})
        self.model_name = self.config.get("name", "google/gemma-4-26B-A4B-it")
        self.enable_thinking = self.config.get("enable_thinking", True)
        self.max_new_tokens = self.config.get("max_new_tokens", 1024)

        self._model = None
        self._processor = None
        self._mode = "none"  # "transformers", "ollama", "cloud"

    async def initialize(self):
        """Try to load model. Fallback: Ollama → Cloud."""
        try:
            await self._init_transformers()
            self._mode = "transformers"
            logger.info("LLM loaded via Transformers (%s)", self.model_name)
        except Exception as e:
            logger.warning("Transformers failed (%s), trying Ollama...", e)
            try:
                await self._init_ollama()
                self._mode = "ollama"
                logger.info("LLM connected via Ollama")
            except Exception as e2:
                logger.warning("Ollama failed (%s). Cloud fallback needed.", e2)
                self._mode = "none"

    async def _init_transformers(self):
        """Load model directly via Hugging Face Transformers."""
        from transformers import AutoProcessor, AutoModelForMultimodalLM

        self._processor = AutoProcessor.from_pretrained(self.model_name)
        self._model = AutoModelForMultimodalLM.from_pretrained(
            self.model_name,
            dtype="auto",
            device_map="auto",
        )
        logger.info("Model loaded: %s on %s", self.model_name, self._model.device)

    async def _init_ollama(self):
        """Check Ollama is running with the right model."""
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.get("http://localhost:11434/api/tags") as resp:
                if resp.status != 200:
                    raise ConnectionError("Ollama not running")
                data = await resp.json()
                models = [m["name"] for m in data.get("models", [])]
                # Check for gemma4 model
                if not any("gemma" in m.lower() for m in models):
                    raise ValueError(f"Gemma model not found in Ollama. Available: {models}")

    async def generate_with_thinking(self, messages: list, image: Optional[Image.Image] = None) -> Optional[dict]:
        """Generate response with thinking channel."""
        if self._mode == "transformers":
            return await self._generate_transformers(messages, image)
        elif self._mode == "ollama":
            return await self._generate_ollama(messages, image)
        else:
            logger.error("No LLM backend available")
            return None

    async def _generate_transformers(self, messages: list, image: Optional[Image.Image] = None) -> dict:
        """Generate via Transformers with thinking mode."""
        # Build the user message with image
        user_msg = messages[-1] if messages else {"content": ""}

        content_list = []
        if image:
            content_list.append({"type": "image"})
        content_list.append({"type": "text", "text": user_msg.get("content", "")})

        prompt_messages = [{"role": "user", "content": content_list}]

        # Apply chat template with thinking
        text = self._processor.apply_chat_template(
            prompt_messages,
            tokenize=False,
            add_generation_prompt=True,
            enable_thinking=self.enable_thinking,
        )

        # Process inputs
        kwargs = {"text": text, "return_tensors": "pt"}
        if image:
            kwargs["images"] = image
        
        inputs = self._processor(**kwargs).to(self._model.device)
        input_len = inputs["input_ids"].shape[-1]

        # Generate
        with torch.no_grad():
            outputs = await asyncio.to_thread(
                self._model.generate,
                **inputs,
                max_new_tokens=self.max_new_tokens,
                do_sample=True,
                temperature=0.7,
            )

        # Parse response
        response = self._processor.decode(outputs[0][input_len:], skip_special_tokens=False)
        
        try:
            result = self._processor.parse_response(response)
            return {
                "thinking": result.get("thinking", ""),
                "content": result.get("content", ""),
                "tool_calls": result.get("tool_calls", []),
            }
        except Exception as e:
            logger.error("parse_response failed: %s", e)
            # Fallback: try to extract manually
            return self._parse_manual(response)

    async def _generate_ollama(self, messages: list, image: Optional[Image.Image] = None) -> dict:
        """Generate via Ollama API."""
        import aiohttp
        import base64
        import io

        # Convert messages to Ollama format
        prompt = ""
        for m in messages:
            role = m["role"]
            content = m["content"]
            if isinstance(content, list):
                texts = [p.get("text", "") for p in content if p.get("type") == "text"]
                content = " ".join(texts)
            prompt += f"{role}: {content}\n"
        prompt += "model:"

        payload = {
            "model": "gemma4:26b-a4b-it-q4_K_M",
            "prompt": prompt,
            "stream": False,
            "options": {"num_predict": self.max_new_tokens}
        }

        if image:
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            payload["images"] = [base64.b64encode(buf.getvalue()).decode()]

        async with aiohttp.ClientSession() as session:
            async with session.post("http://localhost:11434/api/generate", json=payload) as resp:
                data = await resp.json()
                response_text = data.get("response", "")
                return self._parse_manual(response_text)

    def _parse_manual(self, response: str) -> dict:
        """Manually parse response when parse_response fails."""
        thinking = ""
        content = response
        tool_calls = []

        # Try to extract JSON from response
        try:
            # Look for JSON block
            if "```json" in response:
                start = response.index("```json") + 7
                end = response.index("```", start)
                json_str = response[start:end].strip()
                parsed = json.loads(json_str)
                thinking = parsed.get("thinking", "")
                content = parsed.get("result", "") or parsed.get("content", "")
                if parsed.get("action"):
                    tool_calls = [{"name": parsed["action"], "arguments": parsed.get("action_params", {})}]
            elif "{" in response and "}" in response:
                # Try to find JSON object
                start = response.rindex("{")
                end = response.rindex("}") + 1
                json_str = response[start:end]
                parsed = json.loads(json_str)
                thinking = parsed.get("thinking", "")
                content = parsed.get("result", "") or parsed.get("content", "")
                if parsed.get("action"):
                    tool_calls = [{"name": parsed["action"], "arguments": parsed.get("action_params", {})}]
        except (json.JSONDecodeError, ValueError):
            pass

        return {"thinking": thinking, "content": content, "tool_calls": tool_calls}

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def is_ready(self) -> bool:
        return self._mode != "none"
