"""Rank a shop's search results by how much each product photo looks like the user's screenshot.

The extension reads the results on a shop search page the user opened (name, price, link,
photo link). Here we download each photo (safely, see app.safe_fetch), turn it and the
screenshot into image embeddings, and sort by cosine similarity. When the identified
description is sent too ("cream ceramic vase"), each photo is also compared with that text
by CLIP's paired text model, so dried flowers in the same box don't outrank vases. The
models only compare: every name, price and link in the answer is what the shop's page showed.

The models (CLIP ViT-B/32 by default, run on the CPU with ONNX through FastEmbed) are
downloaded once into MODEL_CACHE_DIR on first use.
"""

import hashlib
import logging
import re
import threading
import time
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from decimal import Decimal
from typing import Annotated, Protocol
from urllib.parse import urlsplit

import numpy as np
from pydantic import AfterValidator, BaseModel, Field

from app.config import settings
from app.images import open_jpeg
from app.safe_fetch import MAX_URL_LENGTH, PhotoRefused, fetch_photo

logger = logging.getLogger(__name__)

MAX_CANDIDATES = 30  # a shop's first page; more mostly adds downloads, not better matches
TOP = 3
DOWNLOAD_WORKERS = 8
DOWNLOAD_SECONDS = 20  # photos still missing after this are skipped, so one slow server can't stall the answer

MAX_DESCRIPTION = 200

# Text models trained together with an image model, so text and photo vectors can be compared.
# An image model with no pair here ranks by photo only.
TEXT_MODELS = {"Qdrant/clip-ViT-B-32-vision": "Qdrant/clip-ViT-B-32-text"}

# Product pages on the shops we search. A result must link to one of these.
SHOP_SITES = ("shopee.sg", "shopee.com.my", "lazada.sg", "lazada.com.my", "ikea.com")


def _https_link(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("must be a plain https:// link")
    return url


def _shop_link(url: str) -> str:
    _https_link(url)
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    if not any(host == site or host.endswith("." + site) for site in SHOP_SITES):
        raise ValueError("must be a Shopee, Lazada or IKEA page")
    return url


Link = Annotated[str, Field(max_length=MAX_URL_LENGTH)]


class Candidate(BaseModel):
    """One search result, as the shop's page showed it."""

    title: str = Field(min_length=1, max_length=300)
    url: Annotated[Link, AfterValidator(_shop_link)]
    image: Annotated[Link, AfterValidator(_https_link)]  # where it may come from: safe_fetch decides
    price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    currency: str | None = Field(default=None, pattern=re.compile(r"^[A-Z]{3}$"))


class Match(Candidate):
    rank: int
    score: float  # what the order is by: photo + MATCH_TEXT_WEIGHT * text (higher = closer)
    photo_score: float  # cosine similarity of the two photos, -1 to 1
    text_score: float | None  # cosine similarity of the photo and the description, if sent


class MatchResult(BaseModel):
    matches: list[Match]
    compared: int  # results whose photo was downloaded and compared
    skipped: int  # results whose photo couldn't be downloaded


class Embedder(Protocol):
    def embed(self, jpegs: Sequence[bytes]) -> np.ndarray:
        """One unit-length row per image."""
        ...

    def embed_text(self, text: str) -> np.ndarray | None:
        """A unit-length vector comparable with the image rows, or None if there's no text model."""
        ...


def _unit(rows) -> np.ndarray:
    vectors = np.array(list(rows), dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


class FastEmbedder:
    """The real models, loaded on first use (loading takes a few seconds)."""

    def __init__(self, model_name: str, cache_dir: str) -> None:
        self.model_name = model_name
        self.text_model_name = TEXT_MODELS.get(model_name)
        self.cache_dir = cache_dir
        self._model = None
        self._text_model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import ImageEmbedding  # heavy import: only when needed

                self._model = ImageEmbedding(self.model_name, cache_dir=self.cache_dir)
            return self._model

    def _load_text(self):
        with self._lock:
            if self._text_model is None:
                from fastembed import TextEmbedding

                self._text_model = TextEmbedding(self.text_model_name, cache_dir=self.cache_dir)
            return self._text_model

    def embed(self, jpegs: Sequence[bytes]) -> np.ndarray:
        return _unit(self._load().embed([open_jpeg(j) for j in jpegs]))

    def embed_text(self, text: str) -> np.ndarray | None:
        if self.text_model_name is None:
            return None
        return _unit(self._load_text().embed([text]))[0]


class VectorCache:
    """Recent embeddings, so re-ranking the same page doesn't download every photo again.
    Kept in memory only, and bounded: oldest entries go first."""

    def __init__(self, size: int = 2000) -> None:
        self.size = size
        self._items: OrderedDict[str, np.ndarray] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> np.ndarray | None:
        with self._lock:
            vector = self._items.get(key)
            if vector is not None:
                self._items.move_to_end(key)
            return vector

    def put(self, key: str, vector: np.ndarray) -> None:
        with self._lock:
            self._items[key] = vector
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)


class TooManyRequests(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after


class PerUserLimit:
    """At most `count` rankings per user per `seconds`. Each ranking can download up to 30
    photos, so this stops one account using the server as a downloader."""

    def __init__(self, count: int, seconds: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.count, self.seconds, self.clock = count, seconds, clock
        self._calls: dict[int, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, user_id: int) -> None:
        now = self.clock()
        with self._lock:
            calls = self._calls[user_id]
            while calls and calls[0] <= now - self.seconds:
                calls.popleft()
            if len(calls) >= self.count:
                raise TooManyRequests(int(calls[0] + self.seconds - now) + 1)
            calls.append(now)


def warm_up() -> None:
    """Load the model in the background at startup (downloading it the first time), so the
    first comparison doesn't wait for it. If this fails, the first comparison tries again."""
    def load():
        try:
            if isinstance(embedder, FastEmbedder):
                embedder._load()
                if embedder.text_model_name:
                    embedder._load_text()
        except Exception:  # logged; the API keeps working without it
            logger.exception("Couldn't load the image model %s", settings.match_model)

    threading.Thread(target=load, name="load-image-model", daemon=True).start()


embedder: Embedder = FastEmbedder(settings.match_model, settings.model_cache_dir)
vectors = VectorCache()
limit = PerUserLimit(settings.match_per_minute, 60)


def _key(kind: str, value: str) -> str:
    return f"{settings.match_model}|{kind}|{value}"


def _photo_vectors(images: list[str], download: Callable[[str], bytes]) -> dict[str, np.ndarray]:
    """Embeddings for each distinct photo link. Photos that can't be downloaded are left out."""
    found: dict[str, np.ndarray] = {}
    missing = []
    for url in dict.fromkeys(images):
        cached = vectors.get(_key("photo", url))
        if cached is not None:
            found[url] = cached
        else:
            missing.append(url)
    if not missing:
        return found

    pool = ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS)
    futures = {pool.submit(download, url): url for url in missing}
    done, _ = wait(futures, timeout=DOWNLOAD_SECONDS)
    pool.shutdown(wait=False, cancel_futures=True)
    photos = {}
    for future in done:
        try:
            photos[futures[future]] = future.result()
        except PhotoRefused:
            continue
    if photos:
        for url, vector in zip(photos, embedder.embed(list(photos.values())), strict=True):
            vectors.put(_key("photo", url), vector)
            found[url] = vector
    return found


def clip_prompt(description: str) -> str:
    """'cream ceramic Ceramic Vase' -> 'a photo of a cream ceramic Vase': repeated words
    dropped, in CLIP's usual prompt form."""
    words: list[str] = []
    for word in description.split():
        if word.lower() not in (w.lower() for w in words):
            words.append(word)
    return "a photo of a " + " ".join(words)


def _text_vector(description: str) -> np.ndarray | None:
    prompt = clip_prompt(description)
    key = _key("text", prompt)
    cached = vectors.get(key)
    if cached is None:
        cached = embedder.embed_text(prompt)
        if cached is not None:
            vectors.put(key, cached)
    return cached


class Scored(BaseModel):
    index: int  # position in the list that was ranked
    score: float  # what the order is by: photo + MATCH_TEXT_WEIGHT * text
    photo_score: float
    text_score: float | None


def best(screenshot: bytes, images: list[str], description: str | None = None,
         download: Callable[[str], bytes] | None = None) -> list[Scored]:
    """Every result whose photo could be downloaded, scored and best first. `images` are the
    results' photo links, in the order the shop or search listed them (ties keep that order)."""
    download = download or fetch_photo
    shot_key = _key("shot", hashlib.sha256(screenshot).hexdigest())
    shot = vectors.get(shot_key)
    if shot is None:
        shot = embedder.embed([screenshot])[0]
        vectors.put(shot_key, shot)
    text = _text_vector(description) if description and settings.match_text_weight else None

    photos = _photo_vectors(images, download)
    scored = []
    for i, image in enumerate(images):
        if image not in photos:
            continue
        photo_score = float(photos[image] @ shot)
        text_score = None if text is None else float(photos[image] @ text)
        score = photo_score + (0 if text_score is None else settings.match_text_weight * text_score)
        scored.append(Scored(index=i, score=round(score, 4), photo_score=round(photo_score, 4),
                             text_score=None if text_score is None else round(text_score, 4)))
    scored.sort(key=lambda s: (-s.score, s.index))
    return scored


def rank(screenshot: bytes, candidates: list[Candidate], description: str | None = None,
         download: Callable[[str], bytes] | None = None) -> MatchResult:
    """The TOP results whose photo looks most like the screenshot (and, if given, the
    description), best first."""
    scored = best(screenshot, [c.image for c in candidates], description, download)
    matches = [Match(**candidates[s.index].model_dump(), rank=n, **s.model_dump(exclude={"index"}))
               for n, s in enumerate(scored[:TOP], start=1)]
    return MatchResult(matches=matches, compared=len(scored), skipped=len(candidates) - len(scored))
