[简体中文](GUIDE.md) · [English](GUIDE.en.md) · [日本語](GUIDE.ja.md) · **한국어**

# Godox iT32 필름 TTL · F1.20 사용 설명서

**순정 V1.18 사각 헤드 iT32, X5 N, Nikon F80** 조합 전용입니다. 원형 헤드 iT32R은 지원하지 않습니다. Godox 및 Nikon과 관련이 없는 독립 프로젝트입니다. 먼저 [알려진 문제](TESTING.ko.md)를 확인하세요.

## 버전 선택

| 버전 | X5 N | USB로 확인할 수 있는 정보 |
| --- | --- | --- |
| Photo 촬영용 | BB18 | 직전 1회, 장착 시 기준값, 무선 광량 상한, X5 N 상태 |
| Engineering 검증용 | BB19 | 최근 8회, 무선 발광 시간 정보, 장착 시 접점 기록, 화면 캡처 |

촬영 기능은 같습니다. F1.18 패치에서 올리려면 X5 N도 업데이트해야 합니다. F1.19나 기존 F1.20 시험판에서 같은 종류를 선택하면 X5 N 파일이 같아 진행 표시줄이 나타나지 않을 수 있습니다. 종류를 바꾸면 X5 N도 업데이트될 수 있습니다. 플래시 본체를 순정으로 복구해도 X5 N이 함께 돌아간다는 보장은 없습니다.

## 펌웨어 생성

[릴리스](https://github.com/TIMEKB/Godox-iT32-X5N-Nikon-F80-Film-TTL/releases/tag/F1.20)에서 `Godox-iT32-X5N-Nikon-F80-Film-TTL-F1.20-source.zip`을 내려받아 압축을 풉니다. [Godox 공식 사이트](https://www.godox.com/firmware-flash/)에서 **iT32 Firmware V1.18**을 받아 순정 ZIP을 프로젝트 폴더에 넣습니다. 해당 폴더에서 Python 3.12로 다음 명령을 실행하세요. 순정 BIN 파일도 입력으로 사용할 수 있습니다.

```sh
python3 fttl.py build Godox_iT32_V1.18.zip --profile photo
python3 fttl.py check iT32_F1.20_Photo.bin --profile photo
```

검증용은 두 곳의 `photo`를 `engineering`으로 바꾸고 `iT32_F1.20_Engineering.bin`을 확인합니다. 생성 도구는 표준 라이브러리만 사용하며 순정 파일, 내장 X5 N 이미지와 완성된 파일의 SHA-256을 확인합니다. 기존 파일은 덮어쓰지 않습니다. 검증에 실패하면 중단하세요.

## 설치 및 확인

1. 충분히 충전한 뒤 전원을 끕니다. X5 N과 플래시를 결합한 채 카메라에서 분리합니다. 사람이 없는 빈 벽을 향하게 한 뒤 SET을 누른 채 USB를 연결해 업데이트 모드로 들어갑니다.
2. [순정 설치 안내](https://www.godox.com/firmware-flash/)는 [Godox G3](https://www.godox.com.cn/firmware-G3/) 1.1 이상을 지정합니다. 패치 파일을 G3로 실기에 설치하는 과정은 검증되지 않았습니다. 파일이 거부되면 중단하세요. 기록 중에는 전원과 USB 연결을 유지합니다.
3. 기록이 끝나면 USB를 뽑고 전원 버튼을 길게 눌러 켭니다. X5 N 업데이트가 시작되면 완료될 때까지 기다립니다. 기기 정보에 **F1.20**이 표시되어야 합니다. 파일 내부의 모델명은 순정과 같습니다.
4. 처음 켠 뒤에는 시험 발광 없이 잠시 지켜보세요. 의도치 않은 발광, 이상 발열, 냄새가 있으면 전원을 끄고 케이블을 뽑은 뒤 사용을 중단하세요. 읽기 전용 확인은 PyUSB와 libusb를 설치하고 USB를 다시 연결한 뒤 아래와 같이 실행합니다. 검증용은 `Photo` 대신 `Engineering`을 입력합니다.

```sh
python3 it32_clean_read.py --profile Photo --verify --fresh --seconds 180
```

새 확인 도구는 한자가 누락됐던 같은 이름의 F1.20 시험판을 거부합니다. 진행 표시줄은 업데이트가 시작되었다는 뜻입니다. X5 N의 실제 버전은 응답값으로 확인하세요.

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

**F80의 표준 필름 TTL**은 X 접점으로 본발광을 시작합니다. 카메라가 필름 면에서 반사된 빛을 누적 측정해 필요한 광량에 도달하면 STOP을 보냅니다. 장착된 X5 N이 동조 신호를 해제하면 iT32가 발광을 멈춥니다. 렌즈 초점 거리, 조리개, ISO를 플래시에 미리 보낼 필요가 없습니다. [니콘 필름 면 측광 예시](https://nij.nikon.com/products/lineup/slr/fm3a/features.html) · [F80 사양](https://nij.nikon.com/products/lineup/slr/f80df80s/spec.html)

**니콘 디지털 i-TTL**은 예비 발광을 측정해 본발광 광량을 미리 계산합니다. F80도 호환 렌즈와 플래시를 이용한 3D 균형 조광에서 예비 발광을 사용할 수 있어, 예비 발광만으로 두 방식을 구분하기는 어렵습니다. [니콘 i-TTL 설명 · 영어](https://onlinemanual.nikonimglib.com/d7500/en/18_flash_photography_02.html) · [F80 설명서 80, 88–89쪽](https://nij.nikon.com/cms/support/manual/slr/F80_Jp_07.pdf#page=80)

**f/4에서 f/8로 조이면** 플래시가 주 광원이고 나머지 조건이 같을 때 약 4배의 광량이 필요합니다. F80은 STOP을 더 늦게 보낼 수 있지만 발광 시간과 광량은 정비례하지 않습니다. 무선 전송에는 지연이 있어 플래시에도 상한을 둡니다. f/4 기준을 f/8에 그대로 쓰면 노출이 부족할 수 있습니다. 조리개, 거리, 조명 위치를 바꾸면 기준을 다시 잡으세요.

[첫 화면](README.ko.md) · [검증 및 제한 사항](TESTING.ko.md)
