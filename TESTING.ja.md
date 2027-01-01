[简体中文](TESTING.md) · [English](TESTING.en.md) · **日本語** · [한국어](TESTING.ko.md)

# iT32 / iT32R フィルム TTL · F1.0 検証結果と制限

**プレビュー版。** 従来の F1.20 に代わり、両機種の表示を F1.0 に統一しました。角型 iT32 は純正 V1.18、丸型 iT32R は純正 V1.02 を使用します。両機種の Photo と Engineering はシミュレーションでのみ検証しています。以下は角型の画面をオフラインで再現した例です。実際のフィルム露出は未確認です。

## 純正との違い

| 項目 | 純正 V1.18 / V1.02 | F1.0 |
| --- | --- | --- |
| モード | TTL、M、Multi | 3 モードを維持し、FTTL を追加 |
| カメラ装着時 | 調光補正と撮影距離の目安 | F80 の停止信号を X5 N が中継。推定発光量、制御時間、停止理由を表示 |
| ワイヤレス | 純正の無線制御 | 番号が一致する無線 STOP の受信か、ダイヤルで設定した上限への到達で停止 |
| 同調と待機 | 純正の動作 | FTTL は通常同調のみ。受信を維持するため消費電力が増加。他モードに戻す際は H を再確認 |
| モデリング発光 | ニコン用の連続発光 | 通常モードを含め、この呼び出しを無効化。Multi は使用可能 |

### 1/1 と時間の上限

角型では、純正 M モードの 1/1 の表と発光直前のコンデンサーの測定値から上限を決めます。通常は **3,500 µs**、最大 **4,272 µs** です。ゲート時間は処理時間を含むため、設定値を少し超える場合があります。光学的な発光時間は別途測定が必要です。

| 早期停止 | 最大時間に到達 |
| --- | --- |
| ![装着時、上限の 0.1 µs 前](assets/en-dock-near-maximum.png) | ![装着時の最大時間](assets/en-dock-maximum.png) |
| ![ワイヤレス STOP](assets/en-rx-radio-stop.png) | ![ワイヤレス時の最大時間](assets/en-rx-limit.png) |

上段は装着時の 1/1 判定の境界、下段はワイヤレスの例です。上限に達すると **Max duration** を優先表示します。USB の生データには停止理由が残ります。無線の遅延や灯体の位置によって露出が変わります。

### USB 識別子 · F1.0

| USB | Photo · BB18 | Engineering · BB19 |
| --- | --- | --- |
| iT32 · F100 | `4631303005180000` | `4631303005190100` |
| iT32R · R100 | `5231303001180000` | `5231303001190100` |

両版とも LED のショートカットに対応します。Engineering では USB で画面も読み出せます。

## 検証結果と既知の問題

- **F1.0 オフラインレポート**　[角型 iT32](OFFLINE.json) · [丸型 iT32R](OFFLINE-iT32R.json)。機種別に生成ファイルと再現テストを確認できます。USB 識別子で灯体と種類を判別し、X5 N のバージョンは実際の応答で確認します。
- **丸型の旧版での実機記録**　iT32R F1.20 Film LED2 Engineering と X5 N BB19 で、FTTL から SET の短押しで LED 設定画面を開き、ダイヤルで明るさを調整し、再度 SET を短く押して消灯して戻る操作を確認しました。この間の発光記録は 0 回です。
- **F1.0 で実機確認が必要な項目**　両機種とも半押しや撮影で点灯設定を保って元の画面に戻る動作は未確認です。半押しには X5 N から新たな測光信号が必要で、測光中には届かない場合があります。撮影には発光終了の記録が必要です。発光時の消灯は純正の設定に従います。G3 での導入、電池駆動で画面消灯後の最初の 1 枚、装着時とワイヤレス時のフィルム露出、電池の持ち、両機器の復元も未検証です。
- **旧版の角型での問題**　電源を入れた F80 を操作していないときに X5 N が画面の点灯を要求した例があります。このとき新たな X 同調や発光の記録はありません。元の波形が残っていないため原因は未確定です。初期の BB14 RC1 と BB12 の組み合わせでは、待機中に意図しない連続発光が発生しました。

## ビルドを再現する

Python 3.12 と LLVM 20.1.8 を使います。`LLVM_BIN` に同バージョンの bin ディレクトリを指定し、純正 ZIP 2 個をプロジェクト直下に置きます。出力先には空のディレクトリ `square` と `round` が必要です。再現テストは USB にアクセスしません。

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

配布物はソース、差分、説明書、検証レポートです。純正ファームウェアと書き込みツールは別途入手し、BIN は手元で生成してください。[フォントのライセンス](FONT-LICENSE.txt) · [トップ](README.ja.md) · [導入ガイド](GUIDE.ja.md)
