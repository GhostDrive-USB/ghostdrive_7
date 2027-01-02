# tool_runner.py

import os
import sys
import json
import re
import logging
import importlib.util
from datetime import datetime
from typing import Dict, Any, List, Optional, Union

from core.paths import AGENT_TOOLS_DIR, USB_TOOLS_DIR, EVERYTHING_ELSE
from core.Everything_else.agents.ram_manager import RAMManager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ToolRunner")


class ToolRegistry:
    """Dynamically loads and manages executable python tools directly from host storage."""
    def __init__(self, tools_dir: Optional[str] = None):
        self.tools_dir = tools_dir or AGENT_TOOLS_DIR
        self.usb_tools_dir = USB_TOOLS_DIR
        self.tools: Dict[str, Any] = {}
        self.load_tools()

    def load_tools(self):
        """Scans unique tool directories and registers available modules with TOOL_SPEC."""
        directories_to_scan = list(set([
            os.path.abspath(self.tools_dir),
            os.path.abspath(self.usb_tools_dir)
        ]))
        
        for search_dir in directories_to_scan:
            if not os.path.exists(search_dir):
                continue

            for filename in os.listdir(search_dir):
                if filename.endswith(".py") and not filename.startswith("__"):
                    module_name = filename[:-3]
                    file_path = os.path.join(search_dir, filename)
                    
                    try:
                        spec = importlib.util.spec_from_file_location(module_name, file_path)
                        if spec and spec.loader:
                            mod = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(mod)
                            
                            run_fn = getattr(mod, "run", getattr(mod, "execute", None))
                            
                            if hasattr(mod, "TOOL_SPEC") and run_fn is not None:
                                tool_name = mod.TOOL_SPEC["name"]
                                if tool_name not in self.tools:
                                    self.tools[tool_name] = {
                                        "spec": mod.TOOL_SPEC,
                                        "run": run_fn,
                                        "file_path": file_path
                                    }
                                    logger.info(f"[ToolRegistry] Loaded tool: {tool_name}")
                    except Exception as e:
                        logger.error(f"[ToolRegistry] Failed loading tool {filename}: {e}")

    def get_tool_specs(self) -> List[Dict[str, Any]]:
        """Returns OpenAPI-style JSON specs for all registered tools."""
        return [tool_data["spec"] for tool_data in self.tools.values()]

    def execute_tool(self, tool_name: str, **kwargs) -> str:
        """Executes a loaded tool by name with provided parameters."""
        if tool_name not in self.tools:
            return f"Error: Tool '{tool_name}' is not registered."
        
        try:
            return str(self.tools[tool_name]["run"](**kwargs))
        except Exception as e:
            logger.error(f"[ToolRegistry] Execution error in {tool_name}: {e}")
            return f"Error executing tool '{tool_name}': {str(e)}"

    def get_tool_summaries(self) -> List[Dict[str, str]]:
        """Returns a lightweight name/description list for Stage 1 system prompts."""
        return [
            {
                "name": data["spec"].get("name", ""),
                "description": data["spec"].get("description", "")
            }
            for data in self.tools.values()
        ]


class AgentToolRunner:
    """Multi-stage orchestration engine supporting Intent Analysis, Tool Branching, and Response Proofreading."""
    def __init__(self, ram_manager: RAMManager, max_tokens: int = 1536):
        self.ram_manager = ram_manager
        self.registry = ToolRegistry()
        self.max_tokens = max_tokens



    def _build_budgeted_prompt(
        self,
        builder_fn,
        max_output_tokens: int,
        user_history: Optional[List[str]] = None,
        user_profile: Optional[Dict[str, Any]] = None,
        tool_context: str = "",
        stage_label: str = "Inference"
    ) -> str:
        """
        Measures expected prompt tokens against RAMManager's context budget.
        Progressively sheds temporary/non-essential context if the prompt is too large.
        """
        budget = self.ram_manager.get_available_input_tokens(reserved_output_tokens=max_output_tokens)
        hist = list(user_history) if user_history else []
        prof = dict(user_profile) if user_profile else None
        tools_txt = tool_context or ""

        # Attempt 0: Full context
        prompt = builder_fn(hist, prof, tools_txt)
        if self.ram_manager.estimate_tokens(prompt) <= budget:
            return prompt

        logger.warning(f"[ContextGuard:{stage_label}] Prompt exceeds {budget} token budget. Shedding temporary context...")

        # Step 1: Trim historical conversation turns oldest-first, then drop completely
        while hist:
            hist.pop(0)
            prompt = builder_fn(hist, prof, tools_txt)
            if self.ram_manager.estimate_tokens(prompt) <= budget:
                logger.info(f"[ContextGuard:{stage_label}] Fit achieved after trimming conversation history (remaining turns: {len(hist)}).")
                return prompt

        # Step 2: Drop operator profile context
        if prof:
            prof = None
            prompt = builder_fn([], None, tools_txt)
            if self.ram_manager.estimate_tokens(prompt) <= budget:
                logger.info(f"[ContextGuard:{stage_label}] Fit achieved after shedding operator profile.")
                return prompt

        # Step 3: Truncate bulky tool outputs if present
        if tools_txt and len(tools_txt) > 800:
            while len(tools_txt) > 800:
                tools_txt = tools_txt[: int(len(tools_txt) * 0.7)] + "\n...[Tool output truncated to prevent context overflow]..."
                prompt = builder_fn([], None, tools_txt)
                if self.ram_manager.estimate_tokens(prompt) <= budget:
                    logger.info(f"[ContextGuard:{stage_label}] Fit achieved after truncating tool output.")
                    return prompt

        # Step 4: Last-resort hard character cap so llama_cpp never overflows n_ctx
        max_chars = int(budget * 3.2)
        logger.warning(f"[ContextGuard:{stage_label}] Applying hard character cap ({max_chars} chars) to prevent context crash.")
        return prompt[:max_chars]


    def process_task(
        self, 
        prompt: str, 
        model_filename: Optional[str] = None, 
        system_prompt: str = "", 
        user_history: Optional[List[str]] = None,
        allowed_tools: Optional[List[str]] = None,
        user_profile: Optional[Dict[str, Any]] = None
    ) -> Union[str, List[str]]:
        """Algorithm 1: Profile-aware reactive algorithm for handling user prompts."""
        current_time_str = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")

        self.registry.load_tools()

        if allowed_tools is not None:
            active_tools = [t for t in allowed_tools if t in self.registry.tools]
        else:
            active_tools = list(self.registry.tools.keys())

        deterministic_tools = self._smart_tool_fallback(prompt, active_tools)

        # Stage 1: Intent & Tool Classification (Informed by Operator Profile)
        stage1_meta = self._stage_1_intent_and_tool_classification(
            prompt=prompt, 
            model_filename=model_filename, 
            current_time_str=current_time_str, 
            user_history=user_history, 
            active_tools=active_tools,
            user_profile=user_profile
        )
    
        model_tools = stage1_meta.get("tools", [])
        if not isinstance(model_tools, list):
            model_tools = []

        combined_tools = list(dict.fromkeys(model_tools + deterministic_tools))
        valid_tools = [t for t in combined_tools if t in active_tools]

        needs_tools = len(valid_tools) > 0 or (stage1_meta.get("needs_tools", False) and len(valid_tools) > 0)
        intent = stage1_meta.get("intent", prompt)

        logger.info(f"[Agent] Stage 1 Final Decision -> needs_tools: {needs_tools}, tools: {valid_tools}")

        if needs_tools and valid_tools:
            logger.info(f"[Agent] Stage 2: Executing Multi-Tool Workflow -> {valid_tools}")
            draft_response = self._stage_2_tool_workflow(prompt, valid_tools, intent, model_filename, current_time_str, user_history, system_prompt, user_profile)
            return [self._clean_response_string(draft_response)]
        else:
            logger.info("[Agent] Stage 2: Executing Direct Response Branch")
            draft_response = self._stage_2_direct_response_workflow(prompt, intent, system_prompt, model_filename, current_time_str, user_history, user_profile)

        logger.info("[Agent] Stage 3: Proofreading and Partitioning Output...")
        final_responses = self._stage_3_proofread_and_split(prompt, draft_response, system_prompt, model_filename, user_profile)

        return final_responses

    def _format_user_profile(self, user_profile: Optional[Dict[str, Any]]) -> str:
        if not user_profile:
            return ""
        lines = ["Operator Profile Context:"]
        for k, v in user_profile.items():
            if v and str(v).strip():
                lines.append(f"- {k.replace('_', ' ').title()}: {v}")
        return "\n".join(lines) + "\n\n"

    def _stage_1_intent_and_tool_classification(
        self,
        prompt: str,
        model_filename: Optional[str],
        current_time_str: str,
        user_history: Optional[List[str]],
        active_tools: List[str],
        user_profile: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Evaluates incoming user prompts and determines if external tools are required."""
        available_specs = [
            t for t in self.registry.get_tool_summaries()
            if t["name"] in active_tools
        ]

        def _build_s1(hist, prof, _):
            history_str = self._format_user_history(hist)
            profile_str = self._format_user_profile(prof)
            return f"""You are an Intent Analysis Engine. Analyze the user's request and determine if external tools are required.
Current Date: {current_time_str}

{profile_str}{history_str}Available Tools:
{json.dumps(available_specs, indent=2)}

User Request: "{prompt}"

Output STRICTLY JSON:
```json
{{
  "needs_tools": true,
  "intent": "Core request summary",
  "tools": ["tool_name"]
}}
```"""

        eval_prompt = self._build_budgeted_prompt(
            builder_fn=_build_s1,
            max_output_tokens=256,
            user_history=user_history,
            user_profile=None,  # Keep Stage 1 lean
            stage_label="Stage1"
        )

        try:
            raw_res = self.ram_manager.generate_response(
                prompt=eval_prompt,
                model_filename=model_filename,
                max_tokens=256
            )
            parsed = self._parse_json_action(raw_res)
            if isinstance(parsed, dict):
                return parsed
        except Exception as e:
            logger.error(f"Stage 1 Classification Error: {e}")

        return {"needs_tools": False, "intent": prompt, "tools": []}




    def _format_user_history(self, user_history: Optional[List[str]]) -> str:
        if not user_history:
            return ""
        formatted = "\n".join([f"- Previous User Input: \"{msg}\"" for msg in user_history])
        return f"Recent Conversation Context:\n{formatted}\n\n"

    def _stage_2_tool_workflow(
        self, 
        prompt: str, 
        tools: List[str], 
        intent: str, 
        model_filename: Optional[str], 
        current_time_str: str,
        user_history: Optional[List[str]] = None,
        system_prompt: str = "",
        user_profile: Optional[Dict[str, Any]] = None
    ) -> str:
        aggregated_outputs = []

        for tool_name in tools:
            if tool_name not in self.registry.tools:
                continue
            tool_spec = self.registry.tools[tool_name]["spec"]

            def _build_param(hist, _prof, _tools_ctx, tool_name=tool_name, tool_spec=tool_spec):
                h_str = self._format_user_history(hist)
                return f"""You are a Tool Parameter Extractor for `{tool_name}`.
Current Date: {current_time_str}

{h_str}Tool Specification:
{json.dumps(tool_spec, indent=2)}

Task/Request: "{prompt}"

Extract keyword arguments matching the Tool Specification schema.
Output STRICTLY JSON:
```json
{{
  "kwargs": {{}}
}}
```"""

            param_prompt = self._build_budgeted_prompt(
                builder_fn=_build_param,
                max_output_tokens=256,
                user_history=user_history,
                user_profile=None,
                stage_label=f"Stage2-Params:{tool_name}"
            )

            try:
                param_raw = self.ram_manager.generate_response(
                    prompt=param_prompt,
                    model_filename=model_filename,
                    max_tokens=256
                )
                parsed_params = self._parse_json_action(param_raw)
                kwargs = parsed_params.get("kwargs", {}) if isinstance(parsed_params, dict) else {}

                if isinstance(parsed_params, dict) and "kwargs" not in parsed_params:
                    kwargs = parsed_params

                if not kwargs:
                    parameters_schema = tool_spec.get("parameters", {}).get("properties", {})
                    required_params = tool_spec.get("parameters", {}).get("required", [])
                    
                    for req_param in required_params:
                        param_type = parameters_schema.get(req_param, {}).get("type", "string")
                        if param_type == "string":
                            kwargs[req_param] = prompt
                        elif param_type == "array":
                            kwargs[req_param] = [prompt]

                for k, v in kwargs.items():
                    if isinstance(v, str) and "," in v:
                        param_schema = tool_spec.get("parameters", {}).get("properties", {}).get(k, {})
                        if param_schema.get("type") == "array":
                            kwargs[k] = [item.strip() for item in v.split(",") if item.strip()]

                logger.info(f"[Agent] Executing {tool_name} with parameters: {kwargs}")
                raw_output = self.registry.execute_tool(tool_name, **kwargs)
                aggregated_outputs.append(f"=== TOOL OUTPUT ({tool_name}) ===\n{raw_output}")

            except Exception as e:
                logger.error(f"Stage 2 Tool Execution Error ({tool_name}): {e}")
                aggregated_outputs.append(f"=== TOOL OUTPUT ({tool_name}) ===\nError executing tool: {str(e)}")

        combined_tool_context = "\n\n".join(aggregated_outputs)

        extracted_urls = []
        raw_urls = re.findall(r'https?://[^\s<>"]+|www\.[^\s<>"]+', combined_tool_context)
        for u in raw_urls:
            clean_u = u.rstrip('.,);]')
            if clean_u not in extracted_urls and not clean_u.endswith(("N/A", "N/A/")):
                extracted_urls.append(clean_u)

        persona_directives = system_prompt if system_prompt and system_prompt.strip() else "You are a helpful AI assistant."

        def _build_s2_synth(hist, prof, tools_ctx):
            h_str = self._format_user_history(hist)
            p_str = self._format_user_profile(prof)
            return f"""System Persona & Directives:
{persona_directives}

{p_str}Synthesize a complete and helpful response based strictly on the tool execution outputs, tailored to the operator's profile and directives.
CRITICAL INSTRUCTIONS:
- Do NOT include inline URLs inside your core narrative text.
- Rely on the facts present in the Tool Outputs.

Current Date: {current_time_str}
{h_str}Task: {prompt}

{tools_ctx}

Synthesis Response:"""

        synthesis_prompt = self._build_budgeted_prompt(
            builder_fn=_build_s2_synth,
            max_output_tokens=self.max_tokens,
            user_history=user_history,
            user_profile=user_profile,
            tool_context=combined_tool_context,
            stage_label="Stage2-ToolSynth"
        )

        try:
            synthesized_text = self.ram_manager.generate_response(
                prompt=synthesis_prompt,
                model_filename=model_filename,
                max_tokens=self.max_tokens
            ).strip()

            if extracted_urls:
                sources_block = "\n\n**Sources:**\n" + "\n".join([f"• {url}" for url in extracted_urls[:5]])
                synthesized_text += sources_block

            return synthesized_text

        except Exception as e:
            logger.error(f"Stage 2 Multi-Tool Synthesis Error: {e}")
            return f"Error synthesizing tool outputs: {str(e)}\n\nRaw Outputs:\n{combined_tool_context}"





    def _stage_2_direct_response_workflow(
        self, 
        prompt: str, 
        intent: str, 
        system_prompt: str, 
        model_filename: Optional[str], 
        current_time_str: str,
        user_history: Optional[List[str]] = None,
        user_profile: Optional[Dict[str, Any]] = None
    ) -> str:
        persona_directives = system_prompt if system_prompt and system_prompt.strip() else "You are a helpful AI assistant."

        def _build_s2_direct(hist, prof, _):
            h_str = self._format_user_history(hist)
            p_str = self._format_user_profile(prof)
            return f"""System Persona & Directives:
{persona_directives}

{p_str}Today's Date: {current_time_str}
Intent: {intent}

{h_str}Task / Request: {prompt}

Response:"""

        direct_prompt = self._build_budgeted_prompt(
            builder_fn=_build_s2_direct,
            max_output_tokens=self.max_tokens,
            user_history=user_history,
            user_profile=user_profile,
            stage_label="Stage2-Direct"
        )

        try:
            return self.ram_manager.generate_response(
                prompt=direct_prompt,
                model_filename=model_filename,
                max_tokens=self.max_tokens
            ).strip()
        except Exception as e:
            logger.error(f"Stage 2 Direct Response Error: {e}")
            return f"Error generating response: {str(e)}"




    def _clean_response_string(self, text: str) -> str:
        if not isinstance(text, str):
            text = str(text)

        cleaned = text.strip()
        while (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
            cleaned = cleaned[1:-1].strip()

        cleaned = cleaned.replace('\\"', '"').replace("\\'", "'")
        return cleaned.strip()

    def _stage_3_proofread_and_split(
        self, 
        prompt: str, 
        draft_response: str, 
        system_prompt: str, 
        model_filename: Optional[str],
        user_profile: Optional[Dict[str, Any]] = None
    ) -> List[str]:
        if draft_response.startswith("{") and draft_response.endswith("}"):
            parsed = self._parse_json_action(draft_response)
            if isinstance(parsed, dict):
                draft_response = self._extract_text_from_dict(parsed)

        persona_directives = system_prompt if system_prompt and system_prompt.strip() else "You are a helpful AI assistant."

        def _build_s3(_hist, prof, _tools_ctx):
            p_str = self._format_user_profile(prof)
            return f"""System Persona & Directives:
{persona_directives}

{p_str}Format the draft into clean plain text for messaging while adhering strictly to the System Persona & Directives and Operator Profile context.

STRICT RULES:
1. Maintain the specified persona, tone, vocabulary, and response style.
2. Return a JSON array containing between 1 AND 2 plain text message strings.
3. Preserve all URLs and source references.

Task Context: "{prompt}"

Draft Response:
{draft_response}

Output format:
```json
[
  "First message block...",
  "Second message block..."
]
```"""

        proofread_prompt = self._build_budgeted_prompt(
            builder_fn=_build_s3,
            max_output_tokens=self.max_tokens,
            user_history=None,
            user_profile=user_profile,
            stage_label="Stage3-Proofread"
        )

        try:
            raw_proof = self.ram_manager.generate_response(
                prompt=proofread_prompt,
                model_filename=model_filename,
                max_tokens=self.max_tokens
            )
            parsed = self._parse_json_action(raw_proof)
            if isinstance(parsed, list) and len(parsed) > 0:
                cleaned = []
                for item in parsed[:2]:
                    raw_str = self._extract_text_from_dict(item) if isinstance(item, dict) else str(item)
                    cleaned_str = self._clean_response_string(raw_str)
                    if cleaned_str:
                        cleaned.append(cleaned_str)
                return cleaned if cleaned else [self._clean_response_string(draft_response)]
        except Exception as e:
            logger.error(f"Stage 3 Proofread Error: {e}")

        return [self._clean_response_string(draft_response)]




    def _extract_text_from_dict(self, data: Dict[str, Any]) -> str:
        parts = []
        for k, v in data.items():
            if k in ["message", "response", "text", "content"] and isinstance(v, str):
                parts.append(v)
            elif isinstance(v, dict):
                parts.append(self._extract_text_from_dict(v))
            elif isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        parts.append(self._extract_text_from_dict(item))
                    else:
                        parts.append(str(item))
            else:
                parts.append(f"{k}: {v}")
        return "\n".join(parts)

    def _smart_tool_fallback(self, prompt: str, active_tools: List[str]) -> List[str]:
        clean_prompt = prompt.lower()
        matched = []

        trigger_phrases = {
            "web_search_tool": ["search the web", "search for", "google", "look up", "find news", "news stories", "take a look"],
            "weather_tool": ["weather", "temperature", "forecast"],
            "market_data_tool": ["stock price", "market news", "ticker", "shares", "stock market", "stocks"],
            "system_health_tool": ["system health", "cpu load", "ram usage", "disk space"]
        }

        for tool_name, phrases in trigger_phrases.items():
            if tool_name in active_tools:
                if any(phrase in clean_prompt for phrase in phrases):
                    matched.append(tool_name)

        return matched

    def _parse_json_action(self, text: str) -> Optional[Union[Dict[str, Any], List[Any]]]:
        clean_text = text.strip()
        if "```json" in clean_text:
            clean_text = clean_text.split("```json")[1].split("```")[0]
        elif "```" in clean_text:
            clean_text = clean_text.split("```")[1].split("```")[0]
        clean_text = clean_text.strip()

        dict_start = clean_text.find("{")
        list_start = clean_text.find("[")

        if list_start != -1 and (dict_start == -1 or list_start < dict_start):
            list_end = clean_text.rfind("]")
            if list_end > list_start:
                try:
                    return json.loads(clean_text[list_start:list_end + 1])
                except Exception:
                    pass

        if dict_start != -1:
            dict_end = clean_text.rfind("}")
            if dict_end > dict_start:
                try:
                    return json.loads(clean_text[dict_start:dict_end + 1])
                except Exception:
                    pass

        return None