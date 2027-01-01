[简体中文](TESTING.md) · [English](TESTING.en.md) · [日本語](TESTING.ja.md) · **한국어**

# iT32 / iT32R 필름 TTL · F1.0 검증 결과와 제한 사항

**시험판입니다.** 이전 F1.20에 이어 두 모델의 버전 표기를 F1.0으로 통일했습니다. 사각 헤드 iT32는 순정 V1.18, 원형 헤드 iT32R은 순정 V1.02를 사용합니다. 두 모델의 Photo와 Engineering 모두 시뮬레이션으로만 검증했습니다. 아래 화면은 예시 값으로 사각 헤드 화면을 오프라인에서 재현한 것입니다. 필름 노출은 아직 확인하지 않았습니다.

## 순정과 달라진 점

| 항목 | 순정 V1.18 / V1.02 | F1.0 |
| --- | --- | --- |
| 모드 | TTL, M, Multi | 세 모드를 유지하고 FTTL 추가 |
| 카메라 장착 | 노출 보정과 거리 범위 | X5 N이 F80의 정지 신호를 전달. 추정 광량, 제어 시간, 정지 이유 표시 |
| 무선 | 순정 무선 제어 | 순번이 일치하는 무선 STOP과 다이얼로 설정한 상한 중 먼저 도달한 조건에 따라 정지 |
| 동조와 대기 | 순정 동작 | FTTL은 일반 동조만 지원. 수신을 유지해 배터리 소모가 늘어남. 다른 모드로 돌아갈 때 H 설정 확인 |
| 모델링 발광 | 니콘 모델링 연속 발광 | 일반 모드에서도 해당 기능을 비활성화. Multi는 유지 |

### 1/1과 최대 시간

사각 헤드는 순정 M 모드의 1/1 표와 발광 직전의 커패시터 측정값을 바탕으로 보통 **3,500 µs**, 최대 **4,272 µs**로 제한합니다. 게이트 시간에는 처리 시간이 포함돼 설정값을 조금 넘길 수 있습니다. 빛이 실제로 나오는 시간은 별도 측정이 필요합니다.

| 조기 정지 | 최대 시간 도달 |
| --- | --- |
| ![장착 시 상한 0.1 µs 전](assets/en-dock-near-maximum.png) | ![장착 시 최대 시간](assets/en-dock-maximum.png) |
| ![무선 STOP 수신](assets/en-rx-radio-stop.png) | ![무선 최대 시간](assets/en-rx-limit.png) |

위쪽은 카메라에 장착했을 때 1/1 판정 경계, 아래쪽은 무선 촬영 예시입니다. 최대 시간에 이르면 **Max duration**을 우선 표시합니다. USB 원본 기록에는 정지 원인이 남습니다. 무선 지연과 플래시 위치에 따라 노출이 달라질 수 있습니다.

### USB 식별자 · F1.0

| USB | Photo · BB18 | Engineering · BB19 |
| --- | --- | --- |
| iT32 · F100 | `4631303005180000` | `4631303005190100` |
| iT32R · R100 | `5231303001180000` | `5231303001190100` |

두 버전 모두 LED 바로 가기를 지원합니다. Engineering에서는 USB 화면 캡처도 가능합니다.

## 검증 결과 및 알려진 문제

- **F1.0 오프라인 보고서**　[사각 헤드 iT32](OFFLINE.json) · [원형 헤드 iT32R](OFFLINE-iT32R.json). 모델별 생성 파일과 재현 결과를 확인하세요. USB 식별자로 플래시 모델과 버전을 구별하고 X5 N 버전은 실제 응답으로 확인합니다.
- **이전 원형 헤드 실기 기록**　iT32R F1.20 Film LED2 Engineering과 X5 N BB19에서 FTTL 화면에서 SET을 짧게 눌러 LED 설정을 열고, 다이얼로 밝기를 조절하고, 다시 SET을 짧게 눌러 소등 후 복귀하는 동작을 확인했습니다. 관찰 중 발광 기록은 0회였습니다.
- **F1.0 실기 검증이 필요한 항목**　두 모델 모두 반셔터와 촬영 후 조명 설정을 유지하면서 홈 화면으로 돌아가는 동작은 확인이 필요합니다. 반셔터에는 X5 N의 새 측광 신호가 필요하며 측광 중에는 새 신호가 없을 수 있습니다. 촬영에는 발광 완료 기록이 필요합니다. 발광 시 소등은 순정 설정을 따릅니다. G3 설치, 배터리로 화면이 꺼진 뒤 첫 촬영, 장착 및 무선 촬영 시 필름 노출, 배터리 지속 시간, 두 장치의 원상 복구도 확인해야 합니다.
- **이전 사각 헤드의 문제**　F80을 켜 놓고 조작하지 않았는데 X5 N에서 화면 켜기 요청이 들어온 적이 있습니다. 이때 X 동조나 발광 기록은 늘지 않았습니다. 원본 파형이 없어 원인은 밝혀지지 않았습니다. 초기 BB14 RC1과 BB12 조합에서는 대기 중 의도치 않은 연속 발광이 있었습니다.

## 빌드 재현

Python 3.12와 LLVM 20.1.8을 사용합니다. `LLVM_BIN`에 해당 버전의 bin 디렉터리를 지정하고 순정 ZIP 두 개를 프로젝트 루트에 넣습니다. 출력용으로 `square`와 `round`라는 빈 디렉터리가 필요합니다. 재현 테스트는 USB에 접근하지 않습니다.

```sh
python3 -m pip install -r requirements.txt
python3 src/godox_fttl_package_test.py --it32 Godox_iT32_V1.18.zip --it32r Godox_Firmware_iT32R_V1.02.zip
mkdir square round
python3 src/godox_it32_clean_test.py --factory Godox_iT32_V1.18.zip --output square
python3 src/godox_it32r_fttl_test.py --stock Godox_Firmware_iT32R_V1.02.zip --output round
python3 fttl.py check square/iT32_F1.0_Photo.bin --profile photo
python3 fttl.py check square/iT32_F1.0_Engineering.bin --profile engineering
python3 fttl.py check round/iT32R_F1.0_Photo.bin --profile photo
python3 fttl.py check round/iT32R_F1.0_Engineering.bin --profile engineering
```

저장소에는 소스, 패치, 문서와 보고서가 포함됩니다. 순정 펌웨어와 설치 도구는 별도로 구하고 BIN은 로컬에서 생성하세요. [글꼴 라이선스](FONT-LICENSE.txt) · [첫 화면](README.ko.md) · [사용 설명서](GUIDE.ko.md)
