[简体中文](GUIDE.md) · [English](GUIDE.en.md) · [日本語](GUIDE.ja.md) · **한국어**

# Godox iT32 / iT32R 필름 TTL · F1.0 사용 설명서

**순정 V1.18 사각 헤드 iT32** 또는 **순정 V1.02 원형 헤드 iT32R**을 X5 N, Nikon F80과 함께 사용합니다. 두 모델 모두 F1.0으로 표시되지만 펌웨어는 모델별로 다릅니다. 시뮬레이션으로만 검증한 비공식 시험판입니다. 먼저 [알려진 문제](TESTING.ko.md)를 확인하세요.

## 버전 선택

| 버전 | X5 N | USB로 확인할 수 있는 정보 |
| --- | --- | --- |
| Photo 촬영용 | BB18 | 직전 1회, 장착 시 기준값, 무선 광량 상한, X5 N 상태 |
| Engineering 검증용 | BB19 | 최근 8회, 무선 발광 시간 정보, 장착 시 접점 기록, 화면 캡처 |

두 버전의 촬영 조작은 같습니다. 버전을 바꾸면 X5 N도 업데이트될 수 있습니다. 플래시를 순정으로 복구한 뒤 X5 N 버전은 따로 확인하세요.

## 펌웨어 생성

[F1.0 소스와 패치](https://github.com/TIMEKB/Godox-iT32-X5N-Nikon-F80-Film-TTL/releases/tag/F1.0)의 압축을 풉니다. [Godox 공식 사이트](https://www.godox.com/firmware-flash/)에서 모델에 맞는 순정 ZIP 또는 BIN을 받아 프로젝트 루트에 넣습니다. Python 3.12로 해당 모델의 예시만 실행하세요. `build`는 순정 파일을 읽고 `check`는 생성한 BIN을 검증합니다. 두 명령 모두 입력 파일로 모델을 자동 인식합니다. `--model it32` 또는 `--model it32r`로 직접 지정할 수도 있습니다.

**사각 헤드 iT32 · Photo**

```sh
python3 fttl.py build Godox_iT32_V1.18.zip --profile photo
python3 fttl.py check iT32_F1.0_Photo.bin --profile photo
```

**원형 헤드 iT32R · Engineering**

```sh
python3 fttl.py build Godox_Firmware_iT32R_V1.02.zip --model it32r --profile engineering
python3 fttl.py check iT32R_F1.0_Engineering.bin --model it32r --profile engineering
```

버전을 바꾸려면 두 명령의 `--profile` 값과 확인할 파일 이름을 함께 바꾸세요. 다른 조합의 파일 이름은 `iT32_F1.0_Engineering.bin`과 `iT32R_F1.0_Photo.bin`입니다. 생성 도구는 Python 표준 라이브러리로 순정 파일, 내장 X5 N 이미지와 완성된 BIN의 SHA-256을 확인합니다. 검증에 실패하면 중단하세요. 순정 펌웨어와 설치 도구는 별도로 준비하세요.

## 설치 및 확인

1. 충분히 충전한 뒤 전원을 끕니다. X5 N과 플래시를 결합한 채 카메라에서 분리합니다. 사람이 없는 빈 벽을 향하게 한 뒤 SET을 누른 채 USB를 연결해 업데이트 모드로 들어갑니다.
2. [모델별 순정 설치 안내](https://www.godox.com/firmware-flash/)에 따라 [Godox G3](https://www.godox.com.cn/firmware-G3/) 버전을 고르고 생성 파일의 모델을 확인하세요. 패치 파일을 G3로 실기에 설치하는 과정은 검증되지 않았습니다. 파일이 거부되면 중단하세요. 기록 중에는 전원과 USB 연결을 유지합니다.
3. 기록이 끝나면 USB를 뽑고 전원 버튼을 길게 눌러 켭니다. X5 N 업데이트가 시작되면 완료될 때까지 기다립니다. 기기 정보에 **F1.0**이 표시되어야 합니다. 파일 내부의 모델명은 순정과 같습니다.
4. 처음 켠 뒤에는 시험 발광 없이 잠시 지켜보세요. 의도치 않은 발광, 이상 발열, 냄새가 있으면 전원을 끄고 케이블을 뽑은 뒤 사용을 중단하세요. 읽기 전용 확인은 PyUSB와 libusb를 설치하고 USB를 다시 연결한 뒤 아래와 같이 실행합니다.

첫 줄은 사각 헤드 Photo, 둘째 줄은 원형 헤드 Engineering 예시입니다. 모델에 맞는 한 줄만 선택하고 설치한 버전에 맞춰 실행하세요. 원형 헤드에는 `--it32r`가 필요합니다.

```sh
python3 it32_clean_read.py --profile Photo --verify --fresh --seconds 180
python3 it32_clean_read.py --it32r --profile Engineering --verify --fresh --seconds 180
```

진행 표시줄은 업데이트가 시작되었다는 뜻입니다. X5 N의 실제 버전은 응답값으로 확인하세요.

## SET으로 모델링 LED 조작하기

| iT32R 장착 시 홈 화면 | 모델링 LED |
| --- | --- |
| ![필름 화면](assets/round-dock.png) | ![모델링 조명과 발광 시 소등](assets/round-led.png) |

두 모델 모두 장착 시와 RX 홈 화면에서 같은 방식으로 조작합니다. 그림은 원형 헤드 화면을 오프라인으로 재현한 예입니다.

1. **FTTL 홈 화면**에서 SET을 짧게 누르면 이전 밝기로 LED가 켜집니다. 곧바로 다이얼을 돌려 1~10단계로 조절하세요. 배터리가 부족하면 조명을 켜지 않고 설정 화면만 엽니다.
2. 위쪽 큰 버튼을 눌러 모델링 조명과 발광 시 소등을 각각 설정합니다. 주황색은 켜짐입니다. 아래쪽 밝기 조절 막대도 터치할 수 있습니다.
3. **LED 설정 화면**에서 SET을 다시 짧게 누르면 조명이 꺼지고 원래 화면으로 돌아갑니다. 밝기 막대를 터치한 뒤에도 한 번에 종료할 수 있습니다.

**반셔터 또는 촬영으로 홈 화면에 돌아갈 때는 조명 설정과 밝기를 유지합니다.** 반셔터로 돌아가려면 X5 N에서 새 측광 신호가 들어와야 합니다. 측광 중에 반셔터를 반복하면 새 신호가 없을 수 있습니다. 촬영으로 돌아가려면 발광 완료 기록이 새로 생겨야 합니다. 셔터만 누르면 설정 화면에 그대로 남을 수 있습니다. 발광 시 소등은 순정 설정을 따릅니다. 조명이 켜진 채로 홈 화면에 돌아온 경우 SET으로 설정 화면을 다시 열 수 있습니다.

반셔터와 실제 촬영 후 복귀 동작은 아직 실기에서 확인하지 않았습니다. 아래 촬영 예시는 사각 헤드 화면입니다.

## 촬영

카메라와 플래시를 끈 상태로 장착하고 잠근 뒤 전원을 켭니다. **Wi-Off**를 선택하고 화면을 아래로 쓸어 모드 타일을 **TTL → M → Multi → FTTL** 순서로 전환합니다. F80은 M 모드, 스팟 측광, 1/60초로 시작하고 ISO는 필름에 맞춥니다. [F80의 동조 속도 상한은 1/125초입니다](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=89). 필름 없이 실제 노출을 검증할 수 없으므로 테스트용 필름을 사용하세요.

| 카메라 장착 | 무선 촬영 |
| --- | --- |
| ![카메라 신호로 정지](assets/en-dock-camera.png) | ![장착 시 기준값 유지](assets/en-rx-locked.png) |
| 카메라에서 플래시 노출을 보정하고 기준 사진을 한 장 찍습니다. | X5 N은 카메라에 두고 플래시 본체만 떼어 RX로 전환합니다. 다이얼 한 칸당 약 1/3단씩 상한을 조정합니다. |
| ![타이머가 정지시킨 예](assets/en-dock-limit.png) | ![설정한 광량에 도달](assets/en-rx-local.png) |

- **Camera stop**은 유선 동조 신호가 일찍 해제되거나 유효한 무선 STOP을 받은 경우입니다. **Power reached**는 무선 촬영 시 더 낮게 설정한 상한에 먼저 도달했다는 뜻입니다.
- 추정 광량이 1/1이고 제어 시간이 해당 촬영의 상한에 도달하면 **Max duration**을 우선 표시합니다. 그 외에 타이머로 멈춘 경우는 **Flash timer cutoff**로 표시합니다. 이 문구만으로 적정 노출을 판단할 수 없습니다.
- 카메라에 장착한 상태로 FTTL 촬영을 하면 시간 제한으로 끝난 경우에도 기준값이 갱신됩니다. 무선 촬영은 기준값을 바꾸지 않습니다. 기준값이 없어도 무선 STOP은 동작하지만 다이얼을 조절할 수 없고 최대 시간까지 발광할 수 있습니다.
- 정상 종료하면 모드와 기준값을 저장합니다. 무선 미세 조정값은 전원을 끄거나 다시 장착해 FTTL 촬영을 하면 0으로 돌아갑니다. 초기화하면 기준값이 사라집니다.
- **FTTL OFF**가 표시되면 왼쪽 위 안내에 따라 X5 N 장착 상태와 버전을 확인하거나 고속 동조를 끕니다. **PROFILE ERROR**가 뜨면 일반 TTL을 선택하고 X5 N을 확인한 후 다시 FTTL을 선택합니다.

<details>
<summary>카메라에 장착했을 때 다이얼의 숨은 기능</summary>

![목탁 카운터](assets/en-dock-merit-total.png)

5초 안에 10칸을 넘기면 11번째 칸부터 셉니다. 5초가 지나거나 화면 터치, 버튼 입력, X 동조 또는 새 측광 신호가 감지되면 종료됩니다. 발광량은 바뀌지 않으며 전원을 끄면 카운터가 초기화됩니다.

</details>

## 발광 원리

TTL은 렌즈를 통과한 빛을 측정하는 방식입니다. 측광 시점과 핫슈 접점 신호는 시스템마다 다릅니다.

![필름 TTL과 디지털 i-TTL 측광 시점](assets/ttl-timing-ko.png)

**F80의 표준 필름 TTL**은 X 접점으로 본발광을 시작합니다. 카메라가 필름 면에서 반사된 빛을 누적 측정해 필요한 광량에 도달하면 STOP을 보냅니다. 장착된 X5 N이 동조 신호를 해제하면 플래시가 발광을 멈춥니다. 렌즈 초점 거리, 조리개, ISO를 플래시에 미리 보낼 필요가 없습니다. [니콘 필름 면 측광 예시](https://nij.nikon.com/products/lineup/slr/fm3a/features.html) · [F80 사양](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)

**니콘 디지털 i-TTL**은 예비 발광을 측정해 본발광 광량을 미리 계산합니다. F80도 호환 렌즈와 플래시를 이용한 3D 균형 조광에서 예비 발광을 사용할 수 있어, 예비 발광만으로 두 방식을 구분하기는 어렵습니다. [니콘 i-TTL 설명 · 영어](https://onlinemanual.nikonimglib.com/d7500/en/18_flash_photography_02.html) · [F80 설명서 80, 88–89쪽](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=80)

**f/4에서 f/8로 조이면** 플래시가 주 광원이고 나머지 조건이 같을 때 약 4배의 광량이 필요합니다. F80은 STOP을 더 늦게 보낼 수 있지만 발광 시간과 광량은 정비례하지 않습니다. 무선 전송에는 지연이 있어 플래시에도 상한을 둡니다. f/4 기준을 f/8에 그대로 쓰면 노출이 부족할 수 있습니다. 조리개, 거리, 조명 위치를 바꾸면 기준을 다시 잡으세요.

[첫 화면](README.ko.md) · [검증 및 제한 사항](TESTING.ko.md)
