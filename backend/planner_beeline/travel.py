"""Как передвигаются инженеры: скорости по типам транспорта (ТЗ §2.4.1).

Четыре типа транспорта из справочника ТЗ — автомобиль, велосипед, пешком
и общественный транспорт. У каждого своя надбавка на подход и парковку
и кусочно-постоянная скорость: в плотной застройке медленнее, на вылетных
трассах быстрее.

Почему скорость зависит от расстояния. В выгрузке Юго-Востока есть Домодедово,
Кашира и Ступино — до них 25–91 км от офиса. С единой «городской» скоростью
22 км/ч поездка в Каширу заняла бы четыре часа, и весь кластер стал бы
недостижимым, хотя в контрольном распределении его обслуживают штатно.
Кусочная скорость даёт около 1 ч 50 мин, что близко к реальности.

Все допущения перечислены в docs/ASSUMPTIONS.md (ТЗ §3.2 требует их описать).
"""

from __future__ import annotations

from planner_beeline.models import TRANSPORT_RU, Transport
from planner.core.travel import INF, Segment, TravelPolicy, TravelProfile

PROFILES: dict[str, TravelProfile] = {
    # Автомобиль: +5 мин на парковку и подход (Q&A: мелочи вроде парковки
    # закладываются во время на дорогу, отдельно их не моделируем).
    Transport.CAR.value: TravelProfile(
        overhead_min=5.0,
        segments=(Segment(3.0, 18.0), Segment(10.0, 28.0), Segment(30.0, 45.0), Segment(INF, 65.0)),
    ),
    Transport.BIKE.value: TravelProfile(
        overhead_min=2.0,
        segments=(Segment(INF, 14.0),),
    ),
    Transport.FOOT.value: TravelProfile(
        overhead_min=0.0,
        segments=(Segment(INF, 4.5),),
    ),
    # Общественный транспорт: подход к остановке и ожидание — 12 мин,
    # дальше наземный транспорт, на длинных плечах — метро и электричка.
    Transport.PUBLIC.value: TravelProfile(
        overhead_min=12.0,
        segments=(Segment(3.0, 14.0), Segment(15.0, 20.0), Segment(INF, 45.0)),
    ),
}

#: Расстояния по дорогам берутся по автомобильной сети. Пешеходные срезки
#: и велодорожки дали бы свои расстояния, но метрика пробега в ТЗ одна на план,
#: и километраж в отчётности определяет именно автомобильная сеть.
POLICY = TravelPolicy(
    profiles=PROFILES,
    osrm_profile="driving",
    titles={transport.value: title for transport, title in TRANSPORT_RU.items()},
)
