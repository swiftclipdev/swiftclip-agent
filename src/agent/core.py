"""
Agent Core — Mono-agent loop with Gemma 4 thinking mode.

Boucle : Capturer → Raisonner → Décider → Exécuter
"""

import asyncio
import json
import logging
from typing import Optional, Callable

from ..browser.engine import ActionEngine

logger = logging.getLogger("swiftclip.agent")


class AgentCore:
    """Mono-agent with Gemma 4 thinking + function calling."""

    def __init__(self, engine: ActionEngine, llm_manager, config: dict):
        self.engine = engine
        self.llm = llm_manager
        self.config = config.get("agent", {})
        self.max_iterations = self.config.get("max_iterations", 20)
        self.anti_stutter_threshold = self.config.get("anti_stutter_threshold", 3)

        self.running = False
        self.iteration = 0
        self.history: list[dict] = []
        self.last_actions: list[str] = []  # Anti-bégaiement
        self.on_thinking: Optional[Callable] = None
        self.on_action: Optional[Callable] = None
        self.on_result: Optional[Callable] = None
        self.on_error: Optional[Callable] = None

    async def run(self, objective: str) -> str:
        """Run the agent loop until task is done or max iterations."""
        self.running = True
        self.iteration = 0
        self.history = []
        self.last_actions = []

        # System prompt with available tools
        system_prompt = self._build_system_prompt()

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Objectif : {objective}"}
        ]

        while self.running and self.iteration < self.max_iterations:
            self.iteration += 1
            logger.info("═══ Itération %d/%d ═══", self.iteration, self.max_iterations)

            # 1. Capture screenshot
            capture = await self.engine.screenshot()
            if capture["status"] != "ok":
                logger.error("Screenshot failed: %s", capture.get("message"))
                await asyncio.sleep(1)
                continue

            screenshot_img = capture["image"]

            # 2. Build message with screenshot
            user_content = self._build_user_message(messages, screenshot_img)
            
            # Call LLM with thinking enabled
            result = await self.llm.generate_with_thinking(
                messages=messages,
                image=screenshot_img,
            )

            if not result:
                logger.error("LLM returned empty result")
                continue

            thinking = result.get("thinking", "")
            content = result.get("content", "")
            tool_calls = result.get("tool_calls", [])

            # Notify thinking
            if self.on_thinking and thinking:
                await self._notify(self.on_thinking, thinking)

            # 3. Check for answer (task done)
            if not tool_calls and content:
                if self.on_result:
                    await self._notify(self.on_result, content)
                logger.info("✅ Task completed: %s", content[:200])
                self.running = False
                return content

            # 4. Execute tool calls
            for tc in tool_calls:
                tool_name = tc.get("name", "")
                tool_params = tc.get("arguments", {})

                # Anti-bégaiement check
                action_sig = f"{tool_name}({json.dumps(tool_params, sort_keys=True)})"
                if self._is_stuttering(action_sig):
                    logger.warning("⚠️ Anti-bégaiement: action répétée détectée — %s", action_sig)
                    if self.on_error:
                        await self._notify(self.on_error, f"Boucle détectée : {tool_name} répété {self.anti_stutter_threshold} fois")
                    self.running = False
                    return "Arrêté : boucle détectée par l'anti-bégaiement."

                self.last_actions.append(action_sig)
                if len(self.last_actions) > 10:
                    self.last_actions.pop(0)

                if self.on_action:
                    await self._notify(self.on_action, f"{tool_name}({json.dumps(tool_params)})")

                # Execute
                exec_result = await self.engine.execute(tool_name, tool_params)
                logger.info("  → %s : %s", tool_name, exec_result.get("status"))

                # Add to history
                messages.append({"role": "assistant", "content": content or f"Calling {tool_name}"})
                messages.append({"role": "user", "content": f"Résultat de {tool_name} : {json.dumps(exec_result, default=str)[:2000]}"})

                # Keep history manageable
                if len(messages) > 20:
                    messages = messages[:2] + messages[-18:]

        if self.iteration >= self.max_iterations:
            msg = f"Arrêté : maximum d'itérations atteint ({self.max_iterations})"
            if self.on_result:
                await self._notify(self.on_result, msg)
            return msg

        return "Arrêté par l'utilisateur."

    def stop(self):
        """Stop the agent loop."""
        self.running = False
        logger.info("Agent stopped by user")

    def _is_stuttering(self, action_sig: str) -> bool:
        """Detect if the agent is repeating the same action."""
        count = self.last_actions.count(action_sig)
        return count >= self.anti_stutter_threshold

    def _build_system_prompt(self) -> str:
        """Build system prompt with tool descriptions."""
        tools = self.engine.tools
        tool_descriptions = []
        for name, info in tools.items():
            params = ", ".join(f"{k}: {v}" for k, v in info["params"].items())
            tool_descriptions.append(f"- {name}({params}) : {info['description']}")

        return f"""Tu es un agent navigateur web. Tu contrôles un navigateur Chromium via des outils.

Règles :
1. Analyse le screenshot pour comprendre la page actuelle
2. Utilise les outils disponibles pour accomplir l'objectif
3. Une seule action par itération
4. Si tu es bloqué, essaie une approche différente
5. Quand la tâche est terminée, répond avec le résultat final (sans appeler d'outil)

Outils disponibles :
{chr(10).join(tool_descriptions)}

Réponds en JSON avec les clés suivantes :
- "thinking" : ton raisonnement (analyse de la page, planification)
- "action" : l'outil à appeler (ou null si terminé)
- "action_params" : les paramètres de l'action (ou null)
- "result" : le résultat final (ou null si pas terminé)"""

    def _build_user_message(self, messages: list, screenshot) -> str:
        """Build the user message for this iteration."""
        last_results = [m["content"] for m in messages[-4:] if m["role"] == "user" and "Résultat" in m.get("content", "")]
        context = "\n".join(last_results[-2:]) if last_results else "Première itération."
        return f"Contexte précédent :\n{context}\n\nVoici le screenshot de la page actuelle."

    async def _notify(self, callback: Callable, data):
        """Call callback safely."""
        try:
            if asyncio.iscoroutinefunction(callback):
                await callback(data)
            else:
                callback(data)
        except Exception as e:
            logger.error("Callback error: %s", e)
