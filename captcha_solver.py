"""
Automated hCaptcha solver for Suno generate flows.

Uses gui-wf/Botright (PR#167 merged) for:
- Browser stealth: fingerprint randomization, canvas spoofing, anti-detection
- hCaptcha solving: built-in ONNX CLIP models via page.solve_hcaptcha()
- Proxy support: built-in authenticated proxy passthrough

No Gemini API key needed — everything runs locally with ONNX models.
"""

from __future__ import annotations

import asyncio
import importlib.util
from importlib.machinery import PathFinder
from importlib.machinery import ModuleSpec
import json
import logging
import os
import shutil
import sys
import time
import types
from enum import Enum
from pathlib import Path
from typing import Optional

import httpx
import yaml

logger = logging.getLogger("suno-manager")

BASE_DIR = Path(__file__).resolve().parent
DEBUG_DIR = BASE_DIR / "logs" / "captcha_debug"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
MODEL_CACHE_DIR = BASE_DIR / "tmp" / "model_cache"
HF_HOME_DIR = MODEL_CACHE_DIR / "huggingface"
HF_HUB_DIR = HF_HOME_DIR / "hub"
HF_ASSETS_DIR = HF_HOME_DIR / "assets"
TRANSFORMERS_CACHE_DIR = MODEL_CACHE_DIR / "transformers"
TORCH_HOME_DIR = MODEL_CACHE_DIR / "torch"
HCAPTCHA_RELEASES_API = "https://api.github.com/repos/QIN2DIM/hcaptcha-challenger/releases"
HCAPTCHA_MODEL_TAG_API = (
    "https://api.github.com/repos/QIN2DIM/hcaptcha-challenger/releases/tags/model"
)
HCAPTCHA_OBJECTS_FALLBACKS = (
    "https://raw.githubusercontent.com/QIN2DIM/hcaptcha-challenger/main/archive/src/objects2023.yaml",
    "https://raw.githubusercontent.com/QIN2DIM/hcaptcha-challenger/main/archive/src/objects2022.yaml",
)
HCAPTCHA_HTTP_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
        "Gecko/20100101 Firefox/128.0"
    )
}


def _load_botright_browser_path() -> str:
    """Load an explicit Chromium-family executable path for Botright, if configured.

    Priority:
    1. config.yaml -> suno_api.botright_browser_path
    2. SUNO_BOTRIGHT_BROWSER_PATH env var
    """
    try:
        config_path = BASE_DIR / "config.yaml"
        if config_path.exists():
            cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
            configured = (cfg.get("suno_api", {}) or {}).get("botright_browser_path", "")
            if configured:
                return str(configured).strip()
    except Exception as exc:
        logger.warning("Could not read botright_browser_path from config.yaml: %s", exc)

    return (os.getenv("SUNO_BOTRIGHT_BROWSER_PATH", "") or "").strip()


def _install_botright_warning_patch() -> None:
    """Suppress Botright's direct console warning about missing Ungoogled Chromium.

    The package prints a raw ANSI warning from `Botright.get_browser_engine()`.
    We keep the same browser selection logic, but downgrade the message into our
    structured logger so service logs stay clean.
    """
    try:
        import botright.botright as botright_core
    except Exception:
        return

    original = getattr(botright_core.Botright, "get_browser_engine", None)
    if original is None or getattr(original, "_suno_patched", False):
        return

    def patched_get_browser_engine():
        import browsers

        pw_browsers = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
        if pw_browsers:
            import glob

            matches = glob.glob(os.path.join(pw_browsers, "chromium-*/chrome-linux*/chrome"))
            if matches:
                return {
                    "browser_type": "chromium",
                    "path": matches[0],
                    "display_name": "Playwright Chromium",
                    "version": "bundled",
                }

        explicit_browser_path = _load_botright_browser_path()
        if explicit_browser_path:
            if os.path.exists(explicit_browser_path):
                logger.info("Using configured Botright browser path: %s", explicit_browser_path)
                return {
                    "browser_type": "chromium",
                    "path": explicit_browser_path,
                    "display_name": "Configured Chromium",
                    "version": "configured",
                }
            logger.warning(
                "Configured botright_browser_path does not exist: %s",
                explicit_browser_path,
            )

        if chromium := browsers.get("chromium"):
            return chromium

        logger.info(
            "Ungoogled Chromium not found; Botright will fall back to another Chromium-based browser"
        )

        if chrome := browsers.get("chrome"):
            return chrome

        not_supported = ["firefox", "msie", "opera", "msedge"]
        for browser_engine in browsers.browsers():
            if browser_engine["browser_type"] not in not_supported:
                return browser_engine

        raise EnvironmentError("No Chromium based browser found")

    patched_get_browser_engine._suno_patched = True  # type: ignore[attr-defined]
    botright_core.Botright.get_browser_engine = staticmethod(patched_get_browser_engine)


def _install_hcaptcha_compat_shims(modelhub=None) -> None:
    """Install compatibility shims for botright's legacy hcaptcha imports.

    The currently installed botright package still imports:

    - ``hcaptcha_challenger.agent.AgentV``
    - ``hcaptcha_challenger.agent.AgentConfig``
    - ``hcaptcha_challenger.models.ChallengeSignal``

    Newer ``hcaptcha_challenger`` releases moved these internals under
    ``hcaptcha_challenger.agents.*`` and ``components.middleware``.

    We patch the missing legacy module paths at runtime so the existing
    Botright-based solve flow can keep using the local model pipeline.
    """

    try:
        agent_spec = importlib.util.find_spec("hcaptcha_challenger.agent")
    except ValueError:
        agent_spec = None
    try:
        models_spec = importlib.util.find_spec("hcaptcha_challenger.models")
    except ValueError:
        models_spec = None
    if agent_spec is not None and models_spec is not None:
        return

    if (
        "hcaptcha_challenger.agent" in sys.modules
        and "hcaptcha_challenger.models" in sys.modules
    ):
        return

    class AgentConfig:
        """Lightweight compatibility container for legacy botright calls."""

        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class ChallengeSignal(str, Enum):
        SUCCESS = "success"
        RETRY = "retry"
        BACKCALL = "backcall"

    class _RoboticArm:
        def __init__(self, wrapper: "AgentV") -> None:
            self._wrapper = wrapper

        async def click_checkbox(self) -> None:
            agent = self._wrapper._materialize_agent()
            await agent.handle_checkbox()

    class AgentV:
        """Adapter that maps the old AgentV API onto the new AgentT API."""

        def __init__(self, page, agent_config: Optional[AgentConfig] = None):
            self.page = page
            self.agent_config = agent_config or AgentConfig()
            self._agent = None
            self.robotic_arm = _RoboticArm(self)
            self.cr_list = []

        def _materialize_agent(self):
            if self._agent is None:
                from hcaptcha_challenger.agents.playwright.control import AgentT

                kwargs = dict(getattr(self.agent_config, "kwargs", {}) or {})
                if modelhub is not None and "modelhub" not in kwargs:
                    kwargs["modelhub"] = modelhub
                self._agent = AgentT.from_page(page=self.page, **kwargs)
            return self._agent

        async def wait_for_challenge(self) -> ChallengeSignal:
            agent = self._materialize_agent()
            result = await agent.execute()
            self.cr_list = [agent.cr] if getattr(agent, "cr", None) else []

            result_value = getattr(result, "value", str(result)) if result is not None else ""
            if result_value == ChallengeSignal.SUCCESS.value:
                return ChallengeSignal.SUCCESS
            if result_value == ChallengeSignal.RETRY.value:
                return ChallengeSignal.RETRY
            return ChallengeSignal.BACKCALL

    agent_module = sys.modules.get("hcaptcha_challenger.agent")
    if agent_module is None:
        agent_module = types.ModuleType("hcaptcha_challenger.agent")
        sys.modules["hcaptcha_challenger.agent"] = agent_module
    if getattr(agent_module, "__spec__", None) is None:
        agent_module.__spec__ = ModuleSpec("hcaptcha_challenger.agent", loader=None)
    agent_module.AgentV = AgentV
    agent_module.AgentConfig = AgentConfig

    models_module = sys.modules.get("hcaptcha_challenger.models")
    if models_module is None:
        models_module = types.ModuleType("hcaptcha_challenger.models")
        sys.modules["hcaptcha_challenger.models"] = models_module
    if getattr(models_module, "__spec__", None) is None:
        models_module.__spec__ = ModuleSpec("hcaptcha_challenger.models", loader=None)
    models_module.ChallengeSignal = ChallengeSignal

    logger.info(
        "Installed hcaptcha_challenger compatibility shims for botright legacy imports"
    )


def _configure_local_model_cache() -> None:
    """Use a stable project-local cache for large model downloads."""

    for directory in (
        MODEL_CACHE_DIR,
        HF_HOME_DIR,
        HF_HUB_DIR,
        HF_ASSETS_DIR,
        TRANSFORMERS_CACHE_DIR,
        TORCH_HOME_DIR,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    os.environ.setdefault("HF_HOME", str(HF_HOME_DIR))
    os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(HF_HUB_DIR))
    os.environ.setdefault("HUGGINGFACE_ASSETS_CACHE", str(HF_ASSETS_DIR))
    os.environ.setdefault("TRANSFORMERS_CACHE", str(TRANSFORMERS_CACHE_DIR))
    os.environ.setdefault("TORCH_HOME", str(TORCH_HOME_DIR))


def _is_valid_hcaptcha_objects_payload(payload) -> bool:
    if not isinstance(payload, dict):
        return False

    expected_sections = ("label_alias", "ashes_of_war", "nested_categories", "clip_candidates")
    return any(isinstance(payload.get(key), dict) and payload.get(key) for key in expected_sections)


def _http_get_text(url: str, *, timeout: float = 20.0) -> str:
    with httpx.Client(
        headers=HCAPTCHA_HTTP_HEADERS,
        timeout=timeout,
        follow_redirects=True,
        http2=True,
    ) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp.text


def _http_get_json(url: str, *, timeout: float = 20.0):
    with httpx.Client(
        headers=HCAPTCHA_HTTP_HEADERS,
        timeout=timeout,
        follow_redirects=True,
        http2=True,
    ) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp.json()


def _repair_hcaptcha_objects_metadata(modelhub) -> str:
    """Ensure objects.yaml is a compatible legacy-format manifest.

    The installed `hcaptcha_challenger` version expects the older schema with
    keys like `label_alias` / `ashes_of_war`. Upstream `from_github_repo()`
    still points at `main/src/objects.yaml`, which now returns 404.

    We therefore fetch the newest archive manifest that still matches the
    installed parser contract.
    """

    objects_path = modelhub.objects_path
    objects_path.parent.mkdir(parents=True, exist_ok=True)

    if objects_path.exists():
        try:
            current_payload = yaml.safe_load(objects_path.read_text(encoding="utf8"))
        except Exception as exc:
            logger.warning("Existing hCaptcha objects.yaml is unreadable: %s", exc)
        else:
            if _is_valid_hcaptcha_objects_payload(current_payload):
                logger.info("Using cached compatible hCaptcha objects metadata from %s", objects_path)
                return "cache"
            logger.warning("Existing hCaptcha objects.yaml is invalid; refreshing from fallback source")

    last_error: Exception | None = None
    for candidate_url in HCAPTCHA_OBJECTS_FALLBACKS:
        try:
            text = _http_get_text(candidate_url)
            payload = yaml.safe_load(text)
            if not _is_valid_hcaptcha_objects_payload(payload):
                raise ValueError(f"incompatible schema from {candidate_url}")
            objects_path.write_text(text, encoding="utf8")
            modelhub.objects_url = candidate_url
            logger.info("Loaded compatible hCaptcha objects metadata from %s", candidate_url)
            return candidate_url
        except Exception as exc:
            last_error = exc
            logger.warning("Failed to load hCaptcha objects metadata from %s: %s", candidate_url, exc)

    raise RuntimeError(f"Unable to bootstrap compatible hCaptcha objects metadata: {last_error}")


def _repair_hcaptcha_release_assets(modelhub) -> str:
    """Load the stable `tag=model` GitHub release asset index.

    Upstream `Assets.flush_runtime_assets()` uses `releases[0]`, but the newest
    code releases have empty `assets`. The ONNX models actually live under the
    dedicated `tag=model` release.
    """

    from hcaptcha_challenger.onnx.modelhub import ReleaseAsset

    try:
        release = _http_get_json(HCAPTCHA_MODEL_TAG_API)
    except Exception:
        releases = _http_get_json(HCAPTCHA_RELEASES_API)
        if not isinstance(releases, list):
            raise RuntimeError("Unexpected GitHub releases payload for hcaptcha_challenger")
        release = next((item for item in releases if item.get("tag_name") == "model"), None)
        if release is None:
            release = next((item for item in releases if item.get("assets")), None)
        if release is None:
            raise RuntimeError("No usable GitHub release with hCaptcha ONNX assets was found")

    assets_payload = release.get("assets") or []
    if not assets_payload:
        raise RuntimeError(
            f"GitHub release {release.get('tag_name') or release.get('name')} contains no ONNX assets"
        )

    release_tag = release.get("tag_name") or release.get("name") or "unknown"
    assets_dir = modelhub.assets._assets_dir
    assets_dir.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(assets_dir, ignore_errors=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    modelhub.assets.release_url = HCAPTCHA_MODEL_TAG_API
    modelhub.assets._name2asset = {}
    for asset in assets_payload:
        release_asset = ReleaseAsset(
            id=asset["id"],
            node_id=asset["node_id"],
            name=asset["name"],
            size=asset["size"],
            browser_download_url=asset["browser_download_url"],
        )
        modelhub.assets._name2asset[release_asset.name] = release_asset

    assets_cache_path = assets_dir / f"{int(time.time())}.json"
    assets_cache_path.write_text(
        json.dumps(
            {name: release_asset.__dict__ for name, release_asset in modelhub.assets._name2asset.items()},
            ensure_ascii=True,
            indent=2,
        ),
        encoding="utf8",
    )

    logger.info(
        "Loaded hCaptcha ONNX asset index from GitHub release tag=%s (%d assets)",
        release_tag,
        len(modelhub.assets._name2asset),
    )
    return release_tag


def _log_hcaptcha_model_cache_state() -> None:
    """Log current hCaptcha ONNX model cache state.

    Note: these models are managed by `hcaptcha_challenger` and downloaded from
    its GitHub release/object registry, not from Hugging Face.
    """

    spec = importlib.util.find_spec("hcaptcha_challenger.onnx.modelhub")
    if spec is None or spec.origin is None:
        logger.info("hCaptcha model cache: modelhub module not found yet")
        return

    model_dir = Path(spec.origin).resolve().parent / "models"
    onnx_files = list(model_dir.rglob("*.onnx")) if model_dir.exists() else []
    logger.info(
        "hCaptcha model cache: %d onnx files under %s (source=hcaptcha_challenger GitHub assets)",
        len(onnx_files),
        model_dir,
    )


def _bootstrap_hcaptcha_modelhub():
    """Initialize hcaptcha_challenger model metadata before solving.

    This fetches:
    - objects.yaml task-to-model mappings
    - GitHub release asset index

    Actual ONNX model binaries remain lazily downloaded by `match_net(...)`
    when a concrete challenge type is encountered.
    """

    from hcaptcha_challenger.onnx.modelhub import ModelHub

    modelhub = ModelHub.from_github_repo(lang="en")
    objects_source = _repair_hcaptcha_objects_metadata(modelhub)
    release_tag = _repair_hcaptcha_release_assets(modelhub)
    modelhub.parse_objects()

    logger.info(
        (
            "Bootstrapped hCaptcha modelhub "
            "(objects=%s release=%s labels=%d yolo_models=%d clip_candidates=%d assets=%d)"
        ),
        objects_source,
        release_tag,
        len(modelhub.label_alias),
        len(modelhub.ashes_of_war),
        len(modelhub.clip_candidates),
        len(modelhub.assets._name2asset),
    )

    return modelhub


def _install_recognizer_lazy_shim() -> None:
    """Delay reCAPTCHA model loading until it is actually needed.

    `botright.playwright_mock.page` imports `recognizer.agents.playwright.AsyncChallenger`
    at module import time. The upstream `recognizer` package eagerly imports
    `Detector`, which preloads CLIP / CLIPSeg models from Hugging Face in
    background threads.

    For the Suno hCaptcha path this is unrelated work, but it blocks process
    shutdown and can look like the hCaptcha pipeline itself is failing to
    download required models. We keep reCAPTCHA support available while making
    the heavy detector load lazy.
    """

    if "recognizer" in sys.modules:
        return

    recognizer_spec = PathFinder.find_spec("recognizer", sys.path)
    recognizer_paths = list(recognizer_spec.submodule_search_locations or []) if recognizer_spec else []
    if not recognizer_paths:
        return

    recognizer_root = Path(recognizer_paths[0]).resolve()
    agents_dir = recognizer_root / "agents"
    playwright_dir = agents_dir / "playwright"
    async_control_path = playwright_dir / "async_control.py"
    sync_control_path = playwright_dir / "sync_control.py"

    if not async_control_path.exists():
        return

    agents_paths = [str(agents_dir)]
    playwright_dir_str = str(playwright_dir)

    recognizer_module = types.ModuleType("recognizer")
    recognizer_module.__package__ = "recognizer"
    recognizer_module.__path__ = [str(recognizer_root)]
    recognizer_module.VERSION = "lazy-shim"

    def _recognizer_getattr(name: str):
        if name == "Detector":
            from importlib import import_module

            detector_mod = import_module("recognizer.components.detector")
            return detector_mod.Detector
        raise AttributeError(name)

    recognizer_module.__getattr__ = _recognizer_getattr

    agents_module = types.ModuleType("recognizer.agents")
    agents_module.__package__ = "recognizer.agents"
    agents_module.__path__ = agents_paths

    def _load_private_module(module_name: str, file_path: str):
        module = sys.modules.get(module_name)
        if module is not None:
            return module

        spec = importlib.util.spec_from_file_location(module_name, file_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {module_name} from {file_path}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    class AsyncChallenger:
        def __init__(self, *args, **kwargs):
            self._args = args
            self._kwargs = kwargs
            self._real = None

        def _materialize(self):
            if self._real is None:
                real_mod = _load_private_module(
                    "_recognizer_real_async_control",
                    str(async_control_path),
                )
                self._real = real_mod.AsyncChallenger(*self._args, **self._kwargs)
            return self._real

        async def solve_recaptcha(self):
            return await self._materialize().solve_recaptcha()

        def __getattr__(self, item):
            return getattr(self._materialize(), item)

    class SyncChallenger:
        def __init__(self, *args, **kwargs):
            self._args = args
            self._kwargs = kwargs
            self._real = None

        def _materialize(self):
            if self._real is None:
                if not sync_control_path.exists():
                    raise ImportError("recognizer sync_control not available")
                real_mod = _load_private_module(
                    "_recognizer_real_sync_control",
                    str(sync_control_path),
                )
                self._real = real_mod.SyncChallenger(*self._args, **self._kwargs)
            return self._real

        def solve_recaptcha(self):
            return self._materialize().solve_recaptcha()

        def __getattr__(self, item):
            return getattr(self._materialize(), item)

    playwright_module = types.ModuleType("recognizer.agents.playwright")
    playwright_module.__package__ = "recognizer.agents.playwright"
    playwright_module.__path__ = [playwright_dir_str]
    playwright_module.AsyncChallenger = AsyncChallenger
    playwright_module.SyncChallenger = SyncChallenger
    playwright_module.__all__ = ["AsyncChallenger", "SyncChallenger"]

    sys.modules["recognizer"] = recognizer_module
    sys.modules["recognizer.agents"] = agents_module
    sys.modules["recognizer.agents.playwright"] = playwright_module

    logger.info("Installed recognizer lazy shim to defer reCAPTCHA model preloading")


def _parse_cookie_string(raw: str) -> list[dict]:
    cookies = []
    for part in raw.split("; "):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".suno.com",
            "path": "/",
            "sameSite": "Lax",
        })
    return cookies


class CaptchaSolver:
    """Automated hCaptcha token acquisition using Botright's built-in solver.

    Botright (gui-wf fork) provides:
    - page.solve_hcaptcha() — ONNX CLIP-based solving, no external API needed
    - Automatic browser fingerprint masking (canvas, webdriver, plugins)
    - Authenticated proxy passthrough
    """

    def __init__(self, suno_client):
        self.suno_client = suno_client
        self._cached_token: Optional[str] = None
        self._token_time: float = 0
        self._token_ttl: float = 120
        self._solving: bool = False
        self._solve_event: Optional[asyncio.Event] = None

    @property
    def is_solving(self) -> bool:
        return self._solving

    @property
    def has_valid_token(self) -> bool:
        if not self._cached_token:
            return False
        return (time.time() - self._token_time) < self._token_ttl

    async def check_captcha_required(self) -> bool:
        """Check if Suno requires captcha for generation."""
        try:
            await self.suno_client.ensure_generation_context()
            data = await self.suno_client._request(
                "POST",
                "/api/c/check",
                json={"ctype": "generation"},
                timeout=10,
                android_profile=True,
            )
            required = data.get("required", False)
            logger.info(f"CAPTCHA check: required={required}")
            return required
        except Exception as e:
            logger.warning(f"CAPTCHA check failed: {e} — assuming required")
            return True

    async def get_token(self, force: bool = False) -> Optional[str]:
        """Get a valid captcha token.

        Returns cached token if valid, otherwise solves a new one.
        Returns None if captcha is not required."""
        if not force and self.has_valid_token:
            logger.info("Using cached CAPTCHA token")
            return self._cached_token

        if not force:
            required = await self.check_captcha_required()
            if not required:
                logger.info("CAPTCHA not required for generation")
                self._cached_token = None
                return None

        if self._solving and self._solve_event:
            logger.info("CAPTCHA solve already in progress, waiting...")
            try:
                await asyncio.wait_for(self._solve_event.wait(), timeout=self._token_ttl + 30)
            except asyncio.TimeoutError:
                logger.warning("CAPTCHA solve wait timed out")
                return None
            return self._cached_token

        return await self._solve_captcha()

    async def _solve_captcha(self) -> Optional[str]:
        self._solving = True
        self._solve_event = asyncio.Event()
        try:
            token = await asyncio.wait_for(self._browser_solve(), timeout=180)
            if token:
                self._cached_token = token
                self._token_time = time.time()
                logger.info(f"CAPTCHA token acquired ({len(token)} chars)")
            return token
        except asyncio.TimeoutError:
            logger.error("CAPTCHA browser solve timed out after 180s")
            return None
        except Exception as exc:
            logger.error(f"CAPTCHA solve failed: {type(exc).__name__}: {exc}")
            return None
        finally:
            self._solving = False
            if self._solve_event:
                self._solve_event.set()

    async def _browser_solve(self) -> Optional[str]:
        """Main solver using Botright's built-in hCaptcha solving.

        Flow:
        1. Create Botright session (auto-stealth browser)
        2. Inject Suno session cookies
        3. Navigate to suno.com/create
        4. Trigger hCaptcha challenge (click Create)
        5. page.solve_hcaptcha() — Botright handles everything
        6. Return captcha token
        """
        _configure_local_model_cache()
        _install_recognizer_lazy_shim()
        _log_hcaptcha_model_cache_state()
        modelhub = _bootstrap_hcaptcha_modelhub()
        _install_hcaptcha_compat_shims(modelhub=modelhub)
        _install_botright_warning_patch()
        import botright

        raw_cookie = self.suno_client._serialize_cookies()
        fresh_session_token, refreshed_cookie = self.suno_client.refresh_browser_session_token(raw_cookie)
        cookies = _parse_cookie_string(refreshed_cookie)

        # Build proxy string for Botright
        proxy_str = self._build_botright_proxy()

        botright_client = await botright.Botright(headless=True)
        try:
            browser_kwargs = {}
            if proxy_str:
                browser_kwargs["proxy"] = proxy_str

            context = await botright_client.new_browser(**browser_kwargs)
            page = await context.new_page()

            # Inject Suno session cookies
            await context.add_cookies(cookies)
            page.set_default_timeout(60000)
            page.set_default_navigation_timeout(90000)

            # Navigate to Suno create page
            try:
                await page.goto(
                    "https://suno.com/create",
                    referer="https://www.google.com/",
                    wait_until="domcontentloaded",
                    timeout=90000,
                )
            except Exception:
                logger.warning("Direct create navigation failed, trying homepage first")
                await page.goto(
                    "https://suno.com",
                    wait_until="domcontentloaded",
                    timeout=90000,
                )
                await page.wait_for_timeout(3000)
                create_link = page.locator('a[href="/create"]').first
                if await create_link.is_visible():
                    await create_link.click()
                    try:
                        await page.wait_for_url("**/create", timeout=30000)
                    except Exception:
                        pass
                else:
                    await page.goto(
                        "https://suno.com/create",
                        wait_until="domcontentloaded",
                        timeout=90000,
                    )

            try:
                await page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                logger.debug("networkidle timeout, continuing")

            await self._close_popups(page)
            await page.wait_for_timeout(2000)
            await self._handle_cloudflare_gate(page)

            # Check if we're logged in (no "Log in" button)
            await self._ensure_logged_in(page)

            captcha_token = await self._attempt_hcaptcha_solve(page)
            if not captcha_token:
                await self._trigger_create_button(page)
                await page.wait_for_timeout(3000)
                captcha_token = await self._attempt_hcaptcha_solve(page)

            if captcha_token:
                logger.info(f"Botright returned captcha token ({len(captcha_token)} chars)")
                self.suno_client.token = fresh_session_token
                self.suno_client._token_refreshed_at = asyncio.get_event_loop().time()
            else:
                logger.warning("Botright solve_hcaptcha returned empty token")

            return captcha_token or None

        finally:
            await botright_client.close()

    def _build_botright_proxy(self) -> str | None:
        """Build proxy string in Botright format: user:pass@host:port."""
        proxy = self.suno_client.proxy_url
        if not proxy:
            return None
        from urllib.parse import urlparse
        parsed = urlparse(proxy)
        if parsed.hostname and parsed.port:
            if parsed.username and parsed.password:
                return f"{parsed.username}:{parsed.password}@{parsed.hostname}:{parsed.port}"
            return f"{parsed.hostname}:{parsed.port}"
        return proxy  # pass through as-is for socks5:// etc.

    async def _close_popups(self, page):
        """Close any popups/dialogs that block interaction."""
        selectors = [
            'button[aria-label="Close"]',
            '[aria-label="close"]',
            '[aria-label="Dismiss"]',
            'button:has-text("Got it")',
            'button:has-text("Accept")',
            'button:has-text("OK")',
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2000):
                    await locator.click(force=True)
                    await page.wait_for_timeout(500)
            except Exception:
                pass

    async def _attempt_hcaptcha_solve(self, page) -> Optional[str]:
        """Try Botright's built-in hCaptcha solver once."""
        logger.info("Starting Botright solve_hcaptcha()...")
        try:
            return await asyncio.wait_for(page.solve_hcaptcha(), timeout=120)
        except asyncio.TimeoutError:
            logger.error("Botright solve_hcaptcha timed out after 120s")
            return None
        except Exception as exc:
            logger.warning("Botright solve_hcaptcha raised %s: %s", type(exc).__name__, exc)
            return None

    async def _ensure_logged_in(self, page):
        """Check if we're logged in; if not, try to recover."""
        login_selectors = [
            'button:has-text("Log in")',
            'button:has-text("Sign in")',
            'a:has-text("Log in")',
        ]
        for selector in login_selectors:
            try:
                if await page.locator(selector).first.is_visible(timeout=3000):
                    logger.warning("Login button detected — session may be expired")
                    return
            except Exception:
                pass
        logger.info("Logged-in state confirmed")

    async def _handle_cloudflare_gate(self, page):
        """Detect Cloudflare/Turnstile interstitials and wait for Botright stealth to pass them.

        Botright claims compatibility with Cloudflare Turnstile / interstitial pages
        through its stealth browser layer, but there is no dedicated public
        `solve_turnstile()` API in this build. So here we only:
        1. detect common CF gate markers
        2. wait for automatic clearance / navigation recovery
        3. continue normal hCaptcha flow afterwards
        """
        try:
            title = await page.title()
        except Exception:
            title = ""

        marker_selectors = [
            'text="Just a moment..."',
            'text="Verifying you are human"',
            'iframe[src*="challenge-platform"]',
            'iframe[src*="turnstile"]',
            '[data-sitekey][data-callback]',
            '[name="cf-turnstile-response"]',
            '#challenge-stage',
        ]

        detected = False
        lowered_title = title.lower()
        if "just a moment" in lowered_title or "attention required" in lowered_title:
            detected = True
        else:
            for selector in marker_selectors:
                try:
                    if await page.locator(selector).first.is_visible(timeout=1500):
                        detected = True
                        break
                except Exception:
                    continue

        if not detected:
            return

        logger.info("Cloudflare/Turnstile gate detected — waiting for automatic clearance")

        for attempt in range(24):
            await page.wait_for_timeout(2500)
            try:
                current_url = page.url
            except Exception:
                current_url = ""

            try:
                current_title = (await page.title()).lower()
            except Exception:
                current_title = ""

            if "/create" in current_url and "just a moment" not in current_title and "attention required" not in current_title:
                logger.info("Cloudflare/Turnstile gate cleared automatically")
                return

        logger.warning("Cloudflare/Turnstile gate did not clear within wait window")

    async def _trigger_create_button(self, page):
        """Type a prompt and click Create to trigger hCaptcha challenge."""
        # Type prompt in textarea
        prompt_selectors = [
            'textarea[data-testid="lyrics-textarea"]',
            ".custom-textarea",
            'textarea[placeholder*="lyrics" i]',
            'textarea[placeholder*="song" i]',
            'textarea[placeholder*="prompt" i]',
            "textarea",
            '[contenteditable="true"]',
            'div[role="textbox"]',
        ]
        for selector in prompt_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=5000):
                    await locator.click(force=True)
                    await page.wait_for_timeout(300)
                    await locator.fill("A short instrumental lo-fi piano track")
                    await page.wait_for_timeout(500)
                    logger.info("Prompt typed")
                    break
            except Exception:
                continue

        # Click Create / Generate style button
        button_selectors = [
            'button[aria-label="Create"]',
            'button:has-text("Create")',
            '[role="button"]:has-text("Create")',
            'button[aria-label*="Generate" i]',
            'button:has-text("Generate")',
            '[role="button"]:has-text("Generate")',
            'button:has-text("Make")',
            '[role="button"]:has-text("Make")',
            'button:has-text("Song")',
            '[role="button"]:has-text("Song")',
            'button:has-text("Audio")',
            '[role="button"]:has-text("Audio")',
            'button[type="submit"]',
            '[role="button"]',
        ]

        try:
            button_snapshot = await page.locator('button, [role="button"]').evaluate_all(
                """els => els.slice(0, 120).map(el => ({
                    text: (el.innerText || el.textContent || '').trim(),
                    aria: el.getAttribute('aria-label'),
                    disabled: el.hasAttribute('disabled'),
                    cls: el.className,
                })).filter(x => x.text || x.aria)"""
            )
            interesting = [
                b for b in button_snapshot
                if any(
                    key in ((b.get("text") or "") + " " + (b.get("aria") or "")).lower()
                    for key in ("create", "generate", "make", "song", "audio")
                )
            ]
            if interesting:
                logger.info("Visible action button candidates: %s", interesting[:8])
        except Exception:
            pass

        for selector in button_selectors:
            try:
                button = page.locator(selector).first
                if await button.is_visible(timeout=5000):
                    await button.click(force=True)
                    logger.info("Create button clicked")
                    return
            except Exception:
                continue

        # Fallback: if an hCaptcha widget is already present, try clicking its checkbox area directly.
        hcaptcha_selectors = [
            'iframe[src*="hcaptcha"]',
            '.h-captcha',
            '[data-sitekey]',
            '#checkbox',
        ]
        for selector in hcaptcha_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2500):
                    await locator.click(force=True)
                    logger.info("Clicked hCaptcha widget fallback trigger")
                    return
            except Exception:
                continue

        logger.warning("Could not find Create button or hCaptcha trigger — hCaptcha may not trigger")

    def invalidate_token(self):
        self._cached_token = None
        self._token_time = 0
        logger.info("CAPTCHA token invalidated")
