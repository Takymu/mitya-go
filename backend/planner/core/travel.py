"""Модель времени в пути и расстояний (DESIGN.md §5).

Единая матрица расстояний на сценарий и по матрице времени на каждый режим
передвижения. По умолчанию — офлайн-модель: расстояние по прямой
с коэффициентом извилистости дорог и кусочно-постоянная скорость, в плотной
застройке медленнее, на вылетных трассах быстрее.

Какие бывают режимы и с какой скоростью в них едут, знает предметная
область: она передаёт профили в `TravelPolicy`. Ядро умеет по профилю
посчитать время, но не знает, что «car» — это автомобиль. Коэффициент
извилистости, наоборот, общий: он измерен по дорожной сети, а не по тому,
кто по ней едет.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from planner.infra.paths import CACHE_DIR

EARTH_RADIUS_KM = 6371.0088

#: Дорога всегда длиннее прямой, но во сколько раз — зависит от длины поездки.
#: Значения измерены по реальной дорожной сети: 14 486 пар точек из трёх
#: участков выгрузки сопоставлены с матрицей OSRM (`python -m planner.cli calibrate`).
#: На километровых переездах объезд кварталов даёт 1.74, на межгородских
#: плечах трасса идёт почти по прямой — 1.19. Единый коэффициент 1.3,
#: заложенный в первой редакции, занижал городские расстояния и завышал
#: загородные.
DETOUR_CALIBRATION: tuple[tuple[float, float], ...] = (
    (0.5, 1.74),
    (2.0, 1.61),
    (6.0, 1.48),
    (20.0, 1.25),
    (60.0, 1.19),
)

def detour_factor(straight_km, calibration=DETOUR_CALIBRATION):
    """Коэффициент извилистости для расстояния по прямой.

    Интерполяция по логарифму расстояния — так кривая остаётся гладкой,
    а произведение «расстояние × коэффициент» монотонно растёт: иначе
    поездка на 1.01 км оказывалась бы короче поездки на 0.99 км.
    """
    log_km = np.log10([d for d, _ in calibration])
    factor = np.array([f for _, f in calibration])
    value = np.asarray(straight_km, dtype=float)
    safe = np.maximum(value, 1e-6)
    return np.interp(np.log10(safe), log_km, factor)


@dataclass(frozen=True)
class Segment:
    """Участок пути: до `upto_km` едем со скоростью `speed_kmh`."""

    upto_km: float
    speed_kmh: float


@dataclass(frozen=True)
class TravelProfile:
    """Профиль движения: постоянная надбавка и кусочно-постоянная скорость."""

    overhead_min: float
    segments: tuple[Segment, ...]

    def minutes(self, distance_km: float) -> float:
        if distance_km <= 0:
            return 0.0
        total = self.overhead_min
        remaining = distance_km
        previous = 0.0
        for segment in self.segments:
            span = min(remaining, segment.upto_km - previous)
            if span > 0:
                total += span / segment.speed_kmh * 60.0
                remaining -= span
            previous = segment.upto_km
            if remaining <= 0:
                break
        if remaining > 0:  # хвост за последним порогом идёт по последней скорости
            total += remaining / self.segments[-1].speed_kmh * 60.0
        return total


INF = float("inf")


@dataclass(frozen=True)
class TravelPolicy:
    """Как передвигаются исполнители предметной области.

    `profiles` — режим передвижения (как он записан у исполнителя в поле
    `mode`) и его профиль скорости. `detour` — калибровка извилистости дорог;
    по умолчанию та, что измерена по Москве: она зависит от дорожной сети,
    а не от предметной области. `osrm_profile` — какую сеть спрашивать
    у OSRM за расстояниями.
    """

    profiles: dict[str, TravelProfile]
    detour: tuple[tuple[float, float], ...] = DETOUR_CALIBRATION
    osrm_profile: str = "driving"
    #: Как называть режимы пользователю: «car» → «автомобиль».
    titles: dict[str, str] = field(default_factory=dict)

    def title(self, mode: str) -> str:
        return self.titles.get(mode, mode)

    def profile(self, mode: str) -> TravelProfile:
        try:
            return self.profiles[mode]
        except KeyError:
            known = ", ".join(self.profiles) or "ни одного"
            raise ValueError(f"нет профиля движения «{mode}»; известны: {known}") from None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def _haversine_matrix(points: list[tuple[float, float]]) -> np.ndarray:
    lat = np.radians(np.array([p[0] for p in points], dtype=float))
    lon = np.radians(np.array([p[1] for p in points], dtype=float))
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    h = np.sin(dlat / 2) ** 2 + np.cos(lat)[:, None] * np.cos(lat)[None, :] * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


class TravelModel:
    """Расстояния и времена между точками для каждого режима передвижения.

    Матрицы считаются в памяти при создании сценария: на реальных участках
    (70–85 точек, четыре режима) это занимает 9–17 мс, поэтому сохранять их
    на диск незачем. Матрицы времени кэшируются по режиму внутри объекта.
    """

    def __init__(self, points: list[tuple[float, float]], policy: TravelPolicy) -> None:
        self.points = points
        self.policy = policy
        straight = _haversine_matrix(points)
        self._distance_km = straight * detour_factor(straight, policy.detour)
        np.fill_diagonal(self._distance_km, 0.0)
        self._time_cache: dict[str, np.ndarray] = {}

    @property
    def name(self) -> str:
        return "haversine"

    @property
    def size(self) -> int:
        return len(self.points)

    def distance_m(self) -> np.ndarray:
        """Матрица расстояний в метрах (целые — так их ждёт солвер)."""
        return np.rint(self._distance_km * 1000.0).astype(np.int64)

    def distance_km(self, i: int, j: int) -> float:
        return float(self._distance_km[i, j])

    def time_min(self, mode: str) -> np.ndarray:
        """Матрица времён в пути (целые минуты) для одного режима передвижения."""
        cached = self._time_cache.get(mode)
        if cached is not None:
            return cached
        profile = self.policy.profile(mode)
        flat = self._distance_km.ravel()
        minutes = np.array([profile.minutes(float(d)) for d in flat], dtype=float)
        matrix = np.rint(minutes.reshape(self._distance_km.shape)).astype(np.int64)
        np.fill_diagonal(matrix, 0)
        self._time_cache[mode] = matrix
        return matrix

    def travel(self, mode: str, i: int, j: int) -> tuple[float, int]:
        """(километры, минуты) для одного переезда."""
        return round(self.distance_km(i, j), 3), int(self.time_min(mode)[i, j])


class OsrmTravel(TravelModel):
    """Расстояния по реальной дорожной сети из OSRM (DESIGN.md §5, шаг 14).

    Необязательная возможность, включается переменной окружения ``OSRM_URL``.

    **Берём у OSRM только расстояния, время считаем своими профилями.**
    Так вышло не из лени: публичный сервер отдаёт время в свободном потоке,
    без пробок. На проверке он выдал 9.8 км по центру Москвы за 13 минут —
    это 45 км/ч в рабочий день. План, построенный на таких временах, выглядел
    бы лучше, но был бы невыполним: инженер не успевал бы к клиенту в окно.
    Профили предметной области закладывают городскую скорость, парковку
    и подход, а честные расстояния по дорогам делают их точнее, чем
    оценка «прямая × коэффициент».

    Если сервис недоступен, отвечает ошибкой или присылает неполную матрицу,
    объект остаётся обычной офлайн-моделью: срывать построение плана из-за
    внешней зависимости нельзя, а на защите сети может не быть. Что именно
    использовалось, видно в ``plan.params.travel_model``.
    """

    #: Ограничение публичного сервера на размер запроса.
    MAX_POINTS = 100

    def __init__(
        self,
        points: list[tuple[float, float]],
        policy: TravelPolicy,
        base_url: str,
        timeout_s: float = 60.0,
        cache_dir: "Path | None" = None,
    ) -> None:
        super().__init__(points, policy)
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.cache_dir = cache_dir or (CACHE_DIR / "osrm")
        self.connected = False
        self.errors: list[str] = []
        self._load()

    @property
    def name(self) -> str:
        if not self.connected:
            return "haversine (osrm недоступен)"
        return "osrm (расстояния по дорогам) + профили скоростей"

    # ------------------------------------------------------------- загрузка

    def _cache_path(self) -> "Path":
        payload = json.dumps(
            [[round(lat, 6), round(lon, 6)] for lat, lon in self.points],
            separators=(",", ":"),
        )
        digest = hashlib.sha256(f"{self.policy.osrm_profile}|{payload}".encode()).hexdigest()[:16]
        return self.cache_dir / f"{digest}.npz"

    def _load(self) -> None:
        if len(self.points) > self.MAX_POINTS:
            self.errors.append(
                f"точек {len(self.points)}, предел запроса {self.MAX_POINTS}"
            )
            return

        path = self._cache_path()
        if path.is_file():
            try:
                self._apply(np.load(path)["distance_km"])
                self.connected = True
                return
            except Exception as exc:
                self.errors.append(f"кэш повреждён ({exc}), запрашиваем заново")

        distances = self._fetch()
        if distances is None:
            return
        self._apply(distances)
        self.connected = True
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(path, distance_km=distances)
        except OSError as exc:
            self.errors.append(f"не удалось сохранить кэш: {exc}")

    def _apply(self, distance_km: np.ndarray) -> None:
        """Подменяет расстояния и сбрасывает уже посчитанные времена."""
        if distance_km.shape != (len(self.points), len(self.points)):
            raise ValueError("размер матрицы не совпадает с числом точек")
        self._distance_km = distance_km
        self._time_cache.clear()

    def _fetch(self) -> "np.ndarray | None":
        import httpx

        coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in self.points)
        url = f"{self.base_url}/table/v1/{self.policy.osrm_profile}/{coordinates}"
        try:
            response = httpx.get(url, params={"annotations": "distance"}, timeout=self.timeout_s)
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
            return None

        if payload.get("code") != "Ok" or payload.get("distances") is None:
            self.errors.append(f"ответ без матрицы расстояний ({payload.get('code')})")
            return None

        size = len(self.points)
        try:
            kilometres = np.array(payload["distances"], dtype=float) / 1000.0
            if kilometres.shape != (size, size) or not np.isfinite(kilometres).all():
                raise ValueError("матрица неполная")
        except Exception as exc:
            self.errors.append(str(exc))
            return None

        np.fill_diagonal(kilometres, 0.0)
        return kilometres


def build(
    points: list[tuple[float, float]], policy: TravelPolicy, osrm_url: str | None = None
) -> TravelModel:
    """Модель движения: OSRM, если он задан и отвечает, иначе офлайн-оценка."""
    url = osrm_url or os.environ.get("OSRM_URL")
    if not url:
        return TravelModel(points, policy)
    model = OsrmTravel(points, policy, url)
    return model if model.connected else TravelModel(points, policy)


def describe(policy: TravelPolicy) -> str:
    """Человекочитаемое описание модели — идёт в README и в объяснения плана."""
    factors = ", ".join(f"{d:g} км — ×{f:g}" for d, f in policy.detour)
    lines = [
        "Расстояние: по прямой, умноженной на коэффициент извилистости дорог;"
        f" коэффициент откалиброван по реальной сети ({factors})."
    ]
    for mode, profile in policy.profiles.items():
        parts = []
        previous = 0.0
        for segment in profile.segments:
            bound = "далее" if segment.upto_km == INF else f"до {segment.upto_km:g} км"
            parts.append(f"{bound} — {segment.speed_kmh:g} км/ч")
            previous = segment.upto_km
        overhead = f"+{profile.overhead_min:g} мин " if profile.overhead_min else ""
        lines.append(f"  {mode}: {overhead}{'; '.join(parts)}")
    return "\n".join(lines)
