# SOC Simulator 2.0

SOC（Security Operations Center）の初動調査を体験する教育用シミュレーターです。架空の企業を題材に、アラートの確認、ログの照合、証拠選択、重大度の判定、模擬対応を練習できます。

開発の目的は、セキュリティ初学者が判断を裏付ける証拠を探し、提出後に自分の判断と模範例を比較できるようにすることです。シナリオのログと対応はすべてシミュレーションです。

## 主な機能

- **デモ演習**　検索・種別・時刻でログを絞り込み、証拠・判定・対応を提出します。100点満点の採点、S〜Dランク、解説、再挑戦が利用できます。
- **監視ダッシュボード**　最新アラート、未対応・対応済みなどの件数、認証・通信・重大度のグラフを表示します。固定データと演習中の観測値を区別して扱います。
- **TRAINING**　3分間のシフト演習。次々と発生するログを調べ、模擬遮断、クローズ、引き継ぎを選びます。
- **セッション管理**　演習結果とアラートは同じブラウザセッション内に保持します。セッション終了後は履歴・経験値が初期化されます。

## 3種類のミッション

| ミッション | 調査するログ | 学習ポイント |
| --- | --- | --- |
| Mission 01 不審なログイン | 認証、アクセス監査 | 認証失敗後の成功、MFAの適用状況、認証後の影響範囲 |
| Mission 02 Webアプリケーションへの攻撃 | WAF、Webサーバー | リクエストIDによる照合、検知・遮断・アプリへの到達の違い |
| Mission 03 不審なネットワーク通信 | DNS、ファイアウォール、EDR | 宛先・端末・プロセスの照合、承認された定期通信と未承認通信の判別 |

演習を開くと監視ダッシュボードに未対応アラートが追加されます。ログ絞り込みや提出で調査中に移行し、模擬封じ込めを提出すると対応済み、誤検知としてクローズすると誤検知になります。追加調査や引き継ぎのみの場合は調査中です。ダッシュボードはプレイヤーが実施した対応を記録し、採点画面で対応の妥当性を確認できます。

監視グラフは、演習画面で使う同じログから時刻・認証件数・通信量を5分単位で集計し、固定観測に加えます。模擬封じ込め後の観測も、同じ演習記録に追加されます。

ホームの「プレイヤー情報」とダッシュボードの「プレイヤー」で、得点・調査精度・対応適切性・獲得EXPの履歴を確認できます。1点につき1 EXPを、ミッションごとの自己ベスト更新分だけ付与します。現行の3ミッションでは最大300 EXPで、Junior Analystまで到達できます。永続化にはプレイヤー識別と記録の分離が必要なため、今回はセッション内に保存します。

## 使用技術

- **Python**　シナリオの読み込み、採点、イベントの集計
- **Streamlit**　画面、フォーム、セッション状態
- **Altair・pandas**　監視グラフとログ一覧
- **JSON・pytest**　架空データの管理と回帰テスト

## 起動方法

プロジェクト直下で実行します。ローカル検証にはPython 3.14とStreamlit 1.55を使用しました。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

表示されたローカルURLを開き、ホームの **デモ演習を開始** を選びます。既存のCLI版は `python SOC.py`、旧Web版は `python -m streamlit run soc_app.py` で起動できます。旧版を単体起動した場合は従来どおり `soc_access.csv` に出力し、2.0の画面内では共有CSVに書き込みません。

## ディレクトリ構成

```text
app.py                    2.0の起動入口とナビゲーション
SOC.py / soc_app.py        既存のCLI・Webシフト演習
simulator/
  title.py                ホーム画面
  mission_page.py         調査フォームと結果画面
  mission.py              シナリオ読み込みと採点
  dashboard*.py           監視ダッシュボード
  monitoring.py           演習記録と監視データ集計
  player.py               演習記録からのEXP・ランク・履歴集計
  training_page.py        シフト演習への入口
  data/                   3ミッションと固定監視データ
tests/                    pytestによる回帰テスト
.streamlit/config.toml    ダークテーマ
```

## テスト

```sh
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
```

3ミッションの調査から採点・解説まで、ランク境界、再挑戦、アラートの集計、旧版のシフト終了を検証します。

## AWS公開前の残課題

- Linux環境で依存関係を入れ直し、起動と3ミッションの通しプレイを確認する。
- EC2上のStreamlit・Nginx・HTTPS証明書の更新状態と、WebSocket経由の操作を確認する。
- 公開URLの継続性、公開ポート、監視、費用を確認し、デプロイと切り戻しの手順を記録する。

旧デモの公開手順として、Streamlit Community Cloudを使う場合はGitHub上の対象ブランチ、入口 `app.py`、Python 3.14を指定します。シナリオと監視データは `simulator/data/` に同梱されています。

[Streamlit Community Cloudの手順](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [StreamlitのHTTPS構成](https://docs.streamlit.io/develop/concepts/configuration/https-support)

## 成績の保存と復元

初回に発行されるプレイヤーIDと復元コードは、ホームの「プレイヤー情報」で確認できます。別のブラウザや再接続後は、同じ欄に復元コードを入力すると保存済みの成績と模擬対応履歴を読み込めます。コードを再発行すると以前のコードと、再発行した画面以外の認証済みセッションが無効になります。開いたままの画面も次回操作時または定期確認時に復元画面へ戻ります。進行中の演習や監視グラフのデータは現在のセッションに属します。

既定のSQLiteファイルはプロジェクト直下の `.soc-data/career.sqlite3` です。配置先を指定する場合は起動環境の `SOC_DB_PATH` に絶対パスを設定します。サービス実行ユーザーだけが書き込めるディレクトリを指定してください。

### バックアップと復元

バックアップはSQLiteの `.backup` を使うと起動中でも一貫したスナップショットを作れます。バックアップはアクセス権を限定した場所に置きます。

```sh
umask 077
sqlite3 .soc-data/career.sqlite3 ".backup career-backup.sqlite3"
sqlite3 career-backup.sqlite3 "PRAGMA integrity_check;"
```

復元する前にStreamlitを停止し、現在のDBを別名でバックアップします。次にバックアップから**新しいファイル**を作り、そのファイルを `SOC_DB_PATH` に指定して起動します。既存ファイルを上書きせずに復元結果を確認できます。

```sh
umask 077
sqlite3 career-backup.sqlite3 ".backup .soc-data/career-restored.sqlite3"
sqlite3 .soc-data/career-restored.sqlite3 "PRAGMA integrity_check;"
SOC_DB_PATH="$PWD/.soc-data/career-restored.sqlite3" python3 -m streamlit run app.py
```

整合性検査の結果が `ok` であることと、復元コードで成績を表示できることを確認してください。バックアップ時点の復元コードの状態も復元されます。

## 無料公開デモとローカル版

両方ともリポジトリのルートにある `app.py` を起動します。保存方式はサーバ側の `SOC_STORAGE_MODE` で指定します。

| 設定 | 成績の保存 |
|---|---|
| `sqlite`（既定） | ローカルのSQLiteに保存し、復元コードを利用できます。 |
| `session` | 利用者ごとのStreamlitセッション内に保持します。セッションが終了すると成績、EXP、演習履歴はリセットされます。 |

公開デモを手元で試す場合は `SOC_STORAGE_MODE=session python3 -m streamlit run app.py` を実行します。

Community Cloudでは公開用GitHubブランチ、`app.py`、Python 3.12を選択し、Advanced settingsの **Secrets** に以下を設定します。

```toml
SOC_STORAGE_MODE = "session"
```

起動後に、ホームに公開デモの保存範囲が表示され、プレイヤー情報に復元コードの入力欄がないことを確認します。公開デモに `SOC_DB_PATH` やDBの認証情報は不要です。GitHubには必要なPythonファイル、`requirements.txt`、`.streamlit/config.toml`、`simulator/data/` の4つのJSONを含めます。SQLiteファイルとバックアップ、`.streamlit/secrets.toml`、環境変数ファイル、SSH秘密鍵はローカルで管理してください。

GitHubへ反映した後は、Actionsの「Linux Python 3.12」を手動で実行すると、UbuntuとPython 3.12で依存関係と両モードのテストを確認できます。
