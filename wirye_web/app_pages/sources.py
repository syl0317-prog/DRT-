import streamlit as st

import webdata as w

st.caption("이 웹이 읽는 파일과 출처, 다시 만드는 방법입니다. 가정값과 추정값은 그렇다고 표시합니다.")

rows = [
    ("버스·지하철 시간표", "data/processed/gtfs_wirye/", "국토교통부 TAGO 기반 전국 GTFS 통합본 2024 (CAMUS-LAB 배포)",
     "scripts/clip_gtfs_wirye.py", "출처 표기 필요. 평일·주말 구분 없는 대표일 시간표"),
    ("위례선 트램 시간표", "data/processed/gtfs_tram_wirye/", "서울특별시 도시기반시설본부 문의 기반 가정값, 본선 구간시간은 서울시 보도(2026-02)",
     "scripts/build_tram_gtfs.py", "공식 시간표 미발표. 첫차 06:00·막차 23:30·첨두 10분·비첨두 15분 가정, 지선 소요시간 추정"),
    ("통합 GTFS (버스+지하철+트램)", "data/processed/gtfs_wirye_tram/", "위 두 자료의 합본",
     "scripts/build_tram_gtfs.py", "git 추적 안 함 (크기 약 57MB)"),
    ("행정동 경계", "data/processed/wirye_admin_dongs.geojson", "행정동 경계 ver20230101",
     "scripts/export_wirye_dongs.py", ""),
    ("격자 인구", "data/processed/wirye_grid_population_all.csv", "통계청 2024 100m 격자 인구",
     "scripts/build_wirye_grid_population_all.py", "위례 3개 행정동"),
    ("보행 접근성", "data/processed/walk_access/", "© OpenStreetMap contributors (ODbL)",
     "scripts/build_walk_access.py", "보행속도 1.2 m/s 가정"),
    ("단지 좌표", "data/processed/apartment_master.csv", "K-apt 주소 + OpenStreetMap 단지 경계",
     "scripts/fill_apartment_coords_osm.py", "15곳 OSM 매칭, 검증 필요"),
    ("통행 수요 O-D", "data/processed/od_wirye/", "수도권 생활이동 O-D (서울 열린데이터광장)",
     "scripts/extract_wirye_od.py", "집계 기간 미확인 → 비중만 사용"),
    ("도로 주행속도 (지역)", "data/processed/viewt_speed/", "VIEW-T(KTDB) 백분위 주행속도 2025-12 평일 (팀원 수집)",
     "scripts/build_viewt_speed_factors.py", "성남 위례동 시군도, 07·08·17·18시"),
    ("위례 스마트카드 (버스 통행)", "data/processed/smartcard_wirye/", "수도권 교통카드 TCD 2024-05-20~26 (조교 정제)",
     "scripts/build_smartcard_demand.py", "외부 공개 금지 → 원본·집계 모두 git 밖. 평일 5일 평균"),
    ("노선별 도로 속도", "data/processed/route_speed/",
     "CAMUS-LAB data-road_network_eta (OSM + KTDB 2024 시간대 속도, CC BY-NC 4.0) + VIEW-T",
     "scripts/build_route_road_speeds.py", "도로망 원본(경기·서울 그래프)은 git 밖. 노선 10m 조각을 도로 링크에 매칭"),
]
table = [dict(자료=r[0], 파일=r[1], 출처=r[2], 생성=r[3], 비고=r[4],
              있음=(w.PROJECT / r[1]).exists()) for r in rows]
st.dataframe(table, hide_index=True, alt="데이터 출처와 상태",
             column_config={"있음": st.column_config.CheckboxColumn("파일 있음")})

st.info("통합 GTFS 처럼 git 에 없는 파일은 원본 zip 을 받은 뒤 생성 스크립트를 순서대로 실행해 만듭니다. "
        "실행 방법은 각 스크립트 맨 위 설명에 있습니다.", icon=":material/info:")
