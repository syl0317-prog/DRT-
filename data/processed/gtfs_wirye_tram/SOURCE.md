# 출처

- 데이터: 전국 GTFS 통합본 2024 (GTFS_Korea_2024.zip)
- 제공: 국토교통부 TAGO 기반, CAMUS-LAB 배포
- 주소: https://huggingface.co/datasets/CAMUS-LAB/GTFS-2024/resolve/main/GTFS_Korea_2024.zip
- 라이선스: 출처 표기 필요 — 국토교통부 TAGO 기반
- SHA-256: de64aae98cf819fe3982741b7308bc61f267de070685788ae4179b9e908b0720

보고서·발표 자료에 다음과 같이 표기합니다.

> 자료: 국토교통부 TAGO 기반 전국 GTFS 통합본(2024), CAMUS-LAB 배포.

생성 스크립트: `scripts/clip_gtfs_wirye.py` · 생성 결과 요약: `clip_report.json`

---

# 위례선 트램 GTFS (가상 시간표)

개통 전이라 공식 시간표가 없어, 서울특별시 도시기반시설본부 문의를 바탕으로 한 가정값으로 만든 시간표입니다. 실제 운행 시간표가 아닙니다.

- 구간 소요시간: `data\assumptions\tram_timetable.json` 본선 구간값 (전체 14분, 101→107 약 8분은 서울시 보도 2026-02 근거)
- 첫차 06:00:00 · 막차 23:30:00 · 첨두 10분 (07:00-09:00, 17:00-19:00) · 비첨두 15분: 서울특별시 도시기반시설본부 문의 기반 가정값
- 정거장 좌표: `data/processed/wirye_tram_official_stations.geojson` (unverified)
- 지선 108→109→110: 구간 소요시간 출처가 없어 본선 평균 속도로 추정, 108↔110 셔틀 가정 (estimated)
- route_type=1 은 TAGO 코드의 도시철도 (국제 GTFS 의 0=트램은 TAGO 에서 시내버스)

생성: `scripts/build_tram_gtfs.py`
