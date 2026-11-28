# P4：閉鎖状態のdev初回配備手順

## 有料呼出の合算上限へ切り替える前提

評価・Coaching・STARの有料呼出は同じUTC月のProviderUsageを使い、本人20回・全体600回以下に制限する。
STARの既存JST月カウンタと公開quota応答は互換性のため保持するが、追加の有料枠ではない。
旧版STARの消費履歴を新しい共通カウンタへ自動加算・移行する処理はない。
配備前に入口閉鎖と旧Workerのdrainを確認し、対象UTC月の旧版有料STAR消費が0件である証拠を照合する。
0件を証明できない場合は、別承認の履歴照合・補正、または旧Workerを停止したまま次のUTC月へ移るまで有効化をHOLDする。
既存カウンタの削除・リセットや旧版との混在運転でこの条件を回避しない。実環境の照合・補正はオフライン検証とは別の承認対象。

Terraform更新のAWS非接続準備はIssue #39 qualification手順を参照。
候補CLIの隔離検証は正式Plan/Applyの版変更・旧Saved Plan再利用・過去承認移行を許可しない。
現行の正式実行と既存の復旧証跡は引き続き1.14.9の契約を保持する。

> 2026-11-08: 旧P4調査・検証レポートはGit履歴へ整理しました。本書の操作条件と最新の実環境State・承認資料を照合し、過去の固定値・旧承認をそのまま再利用しないでください。


対象はbootstrap → S3 State移行 → CI保存plan → 閉鎖状態のdev apply。
AWS操作・GitHub設定変更・commit/pushは、この文書の存在だけでは承認されない。
最新の実装・検証状態は P4_VERIFICATION.md を先に確認する。
Linux ZIP importとAWS上のIAM許可・拒否、通知到達、OTPはローカル成功から推定しない。

## 0. 実行前提

### 採用済み recovery State の identity 遷移

`recovery_migration.py verify` は、元 handoff を書き換えず、run 配下の
`identity-adoption.private.json` と `--adoption-sha256` で承認済み destination identity を
指定できる。これは既存の private 証跡＋承認 hash 方式の補足情報であり、receipt ではない。
実ファイルの準備・hash のレビュー・実 verify は別途承認が必要。コード修正やオフラインテストだけで
このファイルを作成せず、運用採用処理も再実行しない。

補足 JSON は `schema_version=1`、`kind=recovery-identity-adoption`、
`status=REMOTE_STATE_OPERATIONAL_ADOPTED_READ_ONLY_VERIFIED`、`terraform_version=1.14.9`、
`workspace=default` と、承認済み handoff の `recovery_handoff_sha256`、
`source_state_sha256`、`source_identity`（lineage/serial）、`destination`（backend 設定全体）、
採用済み `destination_identity`（lineage/serial）のみを持つ。
source serial 34 → 別 lineage の destination serial 1 だけを認める。
lineage 実値はコードに埋め込まず、remote の観測値から承認情報を自動生成しない。
過去の migration VersionId が永続保存されていたとは仮定しない。

補足ファイルが存在する場合は hash 指定の省略・不一致を拒否し、通常 bootstrap 経路や再 migration
へ戻さない。採用情報は、source の保全確認とは分けて destination の照合基準にする。
State 全 JSON の比較では `lineage`/`serial` の承認済み差分と `check_results` aggregate 配列の
順序差だけを許容し、重複数・内部配列・未知 field を含む意味的差分は拒否する。
通常の identity 検査は同一 lineage 内だけで serial 増加を許可できるが、migration 検証中は
serial 増加も許可しない。plan 前後は destination を基準に VersionId と bytes の不変性を維持する。

既存 `verify` は State 読取りに加えて normal plan と receipt 作成まで実行するため、
read-only 確認として起動しない。オフライン検証成功は migration 全体完了・receipt 確定・
dev plan 成功・AWS 配備再開・P4 完了を意味しない。

- 実行者は1人、bootstrap端末は1台。他端末・別cloneから同時実行しない。
- Terraform 1.14.9、Python 3.14、既存lockfileに対応した依存があること。
- 変更レビュー後、明示承認を得てmainへ反映し、cleanなmainを使用する。実行中はSHA・入力を変更しない。
- 東京の対象Accountを確認する。`.env.local`のAccountとRegion、必要ならAWS_PROFILEを設定する。
- AWS認証は既存の短期認証を使う。新規長期Access KeyやIdentity Centerを自動作成しない。
- `.p4-artifacts`はGit管理外・本人限定のprivate保管場所とする。共有フォルダ、junction、symlinkを使わない。
- `TF_LOG`、`TF_LOG_PATH`、`TF_CLI_ARGS*`、外部`TF_DATA_DIR`、非default workspace、endpoint上書きを設定しない。
- 保存plan、private review、Stateにはメールや資源識別情報がある。チャット・CIログ・公開artifactへ貼らない。

次の「Terraform CLIでの設定ファイル指定」節を除き、PowerShellコマンドはリポジトリの`backend`ディレクトリから実行する。
パスやhashは実行者が確認した値に置き換える。実行ごとに終了コード0と期待するstatusを確認する。

## invite-g1 の無期限運用（Ver.1.0）

`terraform/environments/invite` を使う独立した手動配備。東京の既存 `invite/g1/terraform.tfstate`、default workspace、Terraform 1.14.9 と既存 Provider lock を使用する。
PR #43 の CLI・Provider 移行 HOLD と既存 dev 向け実行器のガードを維持する。main 更新に連動する invite Apply はない。
Account、短期 Role、現行 State の lineage・serial・S3 VersionId、固定 main SHA、承認済み Backend ZIP の SHA-256・S3 VersionId、入力ハッシュを private 記録で照合する。

| 工程 | 配備入力 | 実施条件と適用後の確認 |
| --- | --- | --- |
| Plan A | `release_mode = "transition"` | 旧期限より前に開始し、未処理の閉鎖呼び出し、進行中の別配備、入口停止が判明した場合は HOLD。閉鎖 Scheduler を DISABLED、閉鎖 Lambda の予約済み同時実行数を0にし、閉鎖用 IAM を縮小する。CloudFront LIVE と業務5 Alias は旧期限を維持する。共有 ZIP の変更で業務4関数と5 Alias が更新され得る。 |
| 停止確認 | State と AWS の独立読戻し | Scheduler、Lambda の停止と閉鎖 IAM の失効、既存 stream-failure の両送信経路、ログと5アラーム、Recovery、Worker・Streams、API・CloudFront を照合する。IAM はポリシーの読戻しと利用可能なシミュレーターで検証する。 |
| Plan B | `release_mode = "production"` | 停止確認を private 記録に残してから、最新 State と Plan A と同じ承認済み ZIP で新規 Plan を作る。CloudFront LIVE および API/ADMIN/Worker の `live`、Dispatcher の `streams` と `recovery` が実際に参照する発行済み Version の期限0を読戻す。CloudFront の関連付け、Enabled、Deployed を確認する。 |

Plan A の安全確認では、最後に呼び出し可能だった時点から Scheduler の最大保持60秒、Lambda の非同期イベント最大保持3,600秒と実行上限900秒、IAM の反映状況を確認する。実行中の処理は同時実行数0で中断されない。
旧期限まで余裕があり、スケジュール、他の呼び出し経路と保留イベントを照合して懸念を解消できれば固定待機は不要。懸念が残る場合は76分を参考に最後の呼び出し可能時点から見積もり、安全を確認できるまで Plan B は HOLD。
失敗キューの保持期間は実設定を確認し、必要な証跡は期限内に private 保全する。

### saved Plan の審査と承認

1. 承認された Terraform init／Plan の範囲で、承認済み現行入力をコピーする。API、Worker、Streams、Recovery、Frontend、Coaching follow-up、Coaching overall rubric の7フラグは現在値を明示する。隔離・保全、有料枠、認証、監視、予算の設定も現状に合わせる。
2. `terraform plan -input=false -var-file=<private入力> -out=<private saved Plan>` を実行する。State lock を維持し、対象限定 Plan や refresh 無効の Plan は運用に使わない。
3. `terraform show <private saved Plan>` を非公開で審査し、Plan の SHA-256 を計算する。初期化した invite ディレクトリで `python <checkout>/backend/skills/p4/invite_release_plan.py <private saved Plan> --sha256 <SHA-256>` を実行する。ガードは saved Plan の構造、現行設定、遷移、変更属性を検査し、段階と件数だけを出力する。CloudFront LIVE、実効 IAM、実行中・保留中イベントは別途 AWS から確認する。
4. 意図しない差分、作成・削除・再作成、許可範囲外のドリフトや未確定値があれば停止する。読み取り時に Cognito が返す `estimated_number_of_users` だけの変動は、既存ユーザープールが `no-op` の場合に限り許容する。Plan B では、閉鎖用2ロールの `inline_policy` だけに Plan A の権限縮小が反映され、更新後の内容がそれぞれの独立管理ポリシーと一致する読み取り差分も許容する。2ロール・各インラインポリシー・権限境界が全て `no-op` で、実 AWS の停止・IAM 確認の記録がそろっていることを確認する。審査済みの同一ファイルと SHA-256 に対するユーザーの Apply 承認を各段階で取得する。入力・Artifact・State・コードが変わった場合は再 Plan・再承認とする。
5. 適用直前に同じハッシュでガードを再実行し、その saved Plan を一度だけ適用する。Apply 後は State と AWS 設定を照合する。B の成功後に承認済み private 配備入力へ `release_mode = "production"` を保存する。以後の配備は無期限対応済みソースとこのガードを使う。

### 受入・復旧・低コスト運用

- 既存テスト用アカウントで OTP、セッション復元、認可、データ分離、15問、管理機能、チュートリアルを確認する。利用者へのデータ取り扱い案内を確認する。有料 AI は別承認の回数・費用枠内で実施する。
- Frontend の不具合は承認済みの直前正常 Artifact へ切り戻す。Backend の不具合は承認済み旧 ZIP と期限0の構成から新 Version を発行し、Alias を読戻す。期限解除後に閉鎖機能を再開しない。
- 部分失敗・重大障害時は State と実体を独立確認し、到達した段階を完成させる復旧用の新規 Plan と別承認を用意する。障害時の計画停止は既存の入口制御を使用し、監視アラームとデータを保全する。
- 障害通知時は原因、滞留、失敗キューを確認する。配備時は期限0、閉鎖無効、監視維持を確認する。月1回は AWS・Claude の費用と利用量、利用者一覧を確認し、必要に応じてセキュリティ更新や復旧を検討する。
- 2026-12-01 00:00 JST 経過後に既存 URL、OTP、認証済み API、自動閉鎖の不発と STAR の JST 月境界を確認する。同日09:00 JST 経過後は通常評価の UTC 月境界と Worker・Streams・Recovery、アラーム、失敗キュー、滞留、費用を確認する。

## Terraform CLIでの設定ファイル指定

2026-09-23の復旧後は、運用Stateはcanonical recovery runのB/serial 34である。
元の`terraform/bootstrap`には保存証跡のserial 33が残るため、下記の直接bootstrap plan例を
現在の運用確認に使用しない。旧入力・lineage A・旧attemptも再利用しない。現状は§5.1を参照。

この節は**リポジトリルート**から実行する。bootstrapとdevにはコメント付きの
`settings.example.tfvars`を用意している。実値はGit管理外の`settings.tfvars`へ記入する。
別端末や新しいcloneでは次のようにコピーする。既存のローカル設定は上書きしない。

```powershell
foreach ($tfRoot in @('terraform/bootstrap', 'terraform/environments/dev')) {
    $localSettings = Join-Path $tfRoot 'settings.tfvars'
    if (-not (Test-Path -LiteralPath $localSettings)) {
        Copy-Item -LiteralPath (Join-Path $tfRoot 'settings.example.tfvars') -Destination $localSettings
    }
}
```

1. 各`settings.tfvars`をエディタで開き、`REPLACE_ME`を実値へ置換する。
   bootstrapは確認済みAccount・実OIDC Subject・承認済みSES方式と送信元を記入する。
   devはbootstrapの確認済み出力、同一ZIPのS3 key・VersionId・Base64 SHA-256、送信元・通知先を記入する。
2. devの`cors_origins`に実Frontend originを、`monthly_budget_usd`に承認済みの正のUSD額を記入する。
   空のCORSはvalidationで拒否される。限定試験向けdev予算は10.00 USD。Regionは東京、4つの有効化フラグはfalseを維持する。
3. 既存手順に従って短期認証とTerraform初期化を準備し、対象AccountとStateを確認する。
   devのS3 backend設定は`terraform -chdir=terraform/environments/dev init -input=false '-backend-config=<確認済みbackend設定ファイル>'`で別途指定する。
   backend設定ファイルの相対パスはdevディレクトリ基準。既存Stateの移行にこのinit例を流用せず、後述の移行手順に従う。
4. AWS操作の明示承認後、対象に応じて次のplanコマンドを実行する。

```powershell
terraform -chdir=terraform/bootstrap plan -input=false '-var-file=settings.tfvars'
terraform -chdir=terraform/environments/dev plan -input=false '-var-file=settings.tfvars'
```

各対象ディレクトリへ移動済みなら、共通して次を使う。

```powershell
terraform plan -input=false '-var-file=settings.tfvars'
```

`-input=false`により必須変数が不足しても入力待ちにならずエラーで終了する。
設定値の正しさやAWS接続成功を保証する指定ではない。追加の`-var`や複数の`-var-file`は使わず、
このファイルで値を管理する。`terraform plan`だけではこのファイルは読み込まれない。
tfvarsは資源変数用であり、S3 backend設定やAWS認証情報のファイルではない。
Credential・Tokenを記入しない。Terraform CLIは`.env.local`を直接読み込まない。

直接planはP4実行器の承認hash・journal・読戻しを生成しない。
正式な配備・State移行は以下のP4手順を継続する。bootstrapの直接planは実行ディレクトリのStateを使用するため、
P4作業ディレクトリのStateや移行済みS3 Stateと混同し、空のStateからの新規作成計画を適用しない。
既存P4実行器・CIは従来のJSON入力と環境変数を使用し、`settings.tfvars`を取り込まない。
自動読込される`terraform.tfvars`や`*.auto.tfvars`は既存Guardが拒否するため作成しない。

### 成功済みdevのE2E有効化入力

閉鎖配備の読み戻し完了後、E2E用の構成変更が明示承認された場合だけ、
`terraform/environments/dev/validation.example.tfvars.json`の4フラグを、照合済みの
private tfvars JSONへマージする。初回配備のdefaultと`settings.example.tfvars`はfalseを維持する。
このプリセットは自動読込ファイルではなく、単独では配備入力として使用しない。
Account、Region、Budget、CORS、送信元・通知先、固定artifactの値は照合済み入力から保持し、
完成した**単一のprivate tfvars JSON**だけを`-var-file`に指定する。資格情報は含めない。

| 変数 | false → trueで変わる属性 | E2Eでの役割 |
|---|---|---|
| `api_enabled` | HTTP API `disable_execute_api_endpoint`: true → false | 既存HTTP endpointへ到達する |
| `worker_enabled` | Worker event source mapping `enabled`: false → true | SQSの評価要求をWorkerへ渡す |
| `streams_enabled` | Streams mapping `enabled`: false → true | DynamoDBのDispatch記録を既存Dispatcherへ渡す |
| `scheduler_enabled` | recovery schedule `state`: DISABLED → ENABLED | 毎分の復旧処理を検証する |

この有効化は既存4資源のupdateであり、JWT業務ルート、Cognito PASSWORD+EMAIL_OTP、
FakeProvider、Worker MaximumConcurrency2、runtime/memory/timeout/throttle、IAM、
タグ体系、version固定artifactを変更しない。承認されたsaved planをapplyするまではAWSは閉鎖状態のまま。
既存の初回配備CI guardは変更せず、有効化planは承認済みlocal CLI経路で監査する。

性能値はLambda/API Gateway/SQS/DynamoDBの標準metricsと既存Logsから取得する。
route-level detailed metrics、metric filter、dashboard、新しいEMF dimensionを追加しない。
ただし、既存の有効dev安全条件では、
処理開始前に14 alarm（Errors/Throttles6、DLQ2、IntegrityError3、OutcomeUnknown1、
RecoveryHeartbeat1、RecoverySweepLag1）が必要。標準Lambda Errorsだけでは捕捉しない
業務上の不整合・結果不明や復旧停止も検知するため、この依存条件を維持する。
測定目的の新alarmは追加しない。標準解像度の14件を720時間保持したgross料金は$1.40/月、
共有alarm無料枠10件が利用可能なら$0.40/月（残量未確認）。短時間の保有は時間比例で見積る。
既存ZIPのEMFが稼働後に生成するcustom metricsの料金はalarmと別であり、現在の観測0件を
有効化後も0件と仮定しない。[Lambda標準metrics](https://docs.aws.amazon.com/lambda/latest/dg/monitoring-metrics.html)、
[HTTP API metrics](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-metrics.html)、
[EMF](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch_Embedded_Metric_Format.html)、
[CloudWatch料金](https://aws.amazon.com/cloudwatch/pricing/)を参照。

新planは成功済み50-resource Stateを基準に、全updateと新alarmの必要性・料金を監査する。
replace/destroyや説明不能な変更は停止。Git/CI/State/CodeSha256を照合し、saved planのSHA256を確定する。
3回目apply、実際の有効化、Smoke/Performanceは、そのsaved planへの別の明示承認を待つ。

### 検証後のdev閉鎖入力

検証終了後は、`terraform/environments/dev/closure.example.tfvars.json`を、実際に
有効化したprivate tfvars JSONへマージする。変更する入力は上記4フラグのtrue → falseだけ。
Enablementプリセットと回帰テスト、初回配備のclosed defaultは維持する。
Account、Region、Budget、CORS、通知先、固定artifactなどは有効化時の値を保持し、
完成した単一のprivate tfvars JSONだけを新しいclosure planへ指定する。
再検証で修正版Artifactを配備した場合は、その最新の成功applyで使った入力を基準にする。
以前の閉鎖入力を再利用して古いArtifactへ戻さない。閉鎖後も修正版のS3 key・VersionId・
SHA-256とLambda publish版・aliasを保持し、planではLambdaとaliasのno-opを確認する。

成功した有効化applyの最新Stateを基準に、閉鎖planの全件を監査する。既存設計では
API endpoint無効化、Worker/Streams mapping無効化、Scheduler DISABLEDの4 updateと、
有効devに連動する14 CloudWatch Alarmの削除が閉鎖差分となる。baseline 50資源の削除、
replace、artifact/security/runtime/concurrencyの変更、説明不能な差分を認めない。
資源数や差分数は実planで確認し、saved planのSHA-256を確定する。

Smokeまたは性能検証が失敗した場合も、成功したapplyとState/AWSの整合を確認できれば
閉鎖へ進める。検証中にアプリやインフラを修正せず、未検証事項と原因を記録する。

2026-10-06以降は、[承認テンプレート](P4_DEV_VALIDATION_APPROVAL_TEMPLATE.md)を使い、
Enablement applyの承認と同時に、検証後の安全なClosure applyも条件付きで事前承認する。
Closure saved planのSHA-256はapply前に算出・記録する。全件監査でcreate=0、replace=0、
上記4resourceの閉鎖updateだけ、validation用Alarmだけのdestroy、その他baseline no-opを確認し、
Artifact/Lambda版/alias/security/runtime/architecture/Worker上限2/backend/providerを維持する。
Account/Region一致、State整合、State外dev resourceなし、active lockなしも満たせば、
追加のユーザー承認なしでClosure saved planを1回applyする。

ホワイトリスト逸脱またはState不整合・State外resource・active lockがあればapplyせず、
具体的な差分と理由を報告してユーザーへ戻す。EnablementまたはClosure applyのpartial failureは
read-only診断で停止し、再apply・新plan・手動修復で続行しない。

Smoke/PerformanceのPASS・FAIL、性能基準ギリギリ、EMAIL_OTP/SNS inbox未確認は閉鎖を妨げない。
証跡保存からClosure apply・AWS閉鎖読戻しまでを同じ作業で完了し、通常終了状態はclosedとする。
API disabled、Worker/Streams Disabled、Scheduler DISABLED、validation Alarm 0、lockなし、
State外dev resourceなしを読戻す。性能レビューが残る場合は性能検証フラグを維持する。
正式performance gateと実用性を分けて記録し、基準を変更しない。
Closure後の原因分析では、既存証跡・コード・公式資料を読取り、再有効化・新負荷試験・
アプリ/Terraform変更・Artifact build/upload・memory/concurrency/PC変更を行わない。

closure plan作成だけではAWSは閉鎖されずactive idle費用が継続するため、
条件を満たすplanを承認待ちのまま放置しない。この同時承認がない個別の作業では、
ユーザーが与えた承認範囲に従い、閉鎖applyの許可を推測しない。

### ZIPの確定と構成検証

ZIPのkey・VersionId・Base64 SHA-256は、既存CIで固定ソース・依存からLinux ZIPを作成し、
展開・import検証後、versioning付きBucketへuploadした同一成果物から取得する。
ローカルで直接planするときだけ3値を同時に転記する。CI自体はこれらを自動生成するため手動設定は不要。
プレースホルダーのままならplanのvalidationで停止するのが期待動作。
形式検証はS3実在性・ZIPとのhash一致を保証しない。
`terraform validate`は構成の検証であり、`settings.tfvars`の実値検証ではない。

### 確認用planとprivate保存plan

`-out`なしのNoteはエラーではない。後の通常applyでは再計画され、表示内容と異なる可能性がある。
以下はリポジトリルートからの直接CLI用保存例。AWS操作の承認とZIP実値の確定後だけ実行する。
保存ディレクトリは本人限定とし、共有フォルダ・junction・symlinkを使わない。

```powershell
$privateRoot = Join-Path (Get-Location).Path '.p4-artifacts'
$planDirectory = Join-Path $privateRoot ('dev-plan-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $planDirectory) { throw 'Plan directory already exists' }
New-Item -ItemType Directory -Path $planDirectory -ErrorAction Stop | Out-Null
$planPath = Join-Path (Resolve-Path -LiteralPath $planDirectory).Path 'dev.tfplan'
if (Test-Path -LiteralPath $planPath) { throw 'Plan file already exists' }
terraform -chdir=terraform/environments/dev plan -input=false '-var-file=settings.tfvars' "-out=$planPath"
if ($LASTEXITCODE -ne 0) { throw 'Plan failed; do not review or apply its output file' }
```

保存planには入力値等が含まれる。Git・公開artifact・チャットへ掲載しない。
このファイルはP4実行器のbinding・承認hash・journal付き成果物として流用しない。
正式な配備は以下の既存手順で保存planをレビューして行う。
WorkIndexの記法変更後の実planでテーブル置換やGSI再作成が出た場合はapplyせず調査する。
offline mock成功は実Stateに対する無変更の証明ではない。

## 1. GitHub dev EnvironmentとOIDC Claim

### 限定試験用USD入力とpackage差分判定

配備補助の新入力は `monthly_budget_usd: "10.00"`。
正の10進文字列で小数2桁までを受け付け、2桁へ正規化する。
旧 `jpy_per_usd`＋`budget_rate_date` 形式も既存計算を維持する。
新旧混在・どちらもなし・未知キー・指数/boolean/NaN/Infinity/0/負数は拒否する。
Terraform output manifest構造とartifact manifestは変更しない。
GitHub保存済み入力の移行時は旧為替2キーを外しUSDキーを入れる。自動変更しない。

P4 offline package jobはpushのbefore→after、PRのbase merge-base→headを比較し、
runtime source、依存定義/lock、Lambda package builderの変更時だけ実行する。
複数commitも含める。比較元commitを取得できなければエラーとする。
手動workflow/reusable呼出しは実在する祖先 `package_base_sha` を指定する。
infra/tools/tests/docsだけの変更ではpackageをskipし、build成功とは数えない。
fixtureのpackage安全性単体テストはBackend offline CIで継続する。
今回の正式saved planはローカルCLI経路で固定S3 versionを使い、build/upload付き配備jobを起動しない。
監視と終了手順は サーバレス最適化を参照。

明示承認後、RepositoryのEnvironment `dev`をmain限定で作成・確認する。
required reviewerは設定しない。workflowコードの変更権限を持つ人が配備Roleを利用できる境界である。
4 Roleの分離は権限セットの分離であり、同じdev Subjectを信頼する場合の人の分離ではない。

Actionsの **P4 OIDC claim discovery (no AWS)** をmainから手動実行する。
このworkflowはAWS認証を行わず、issuer/aud/sub/Repository識別情報だけを表示する。
Token本文を保存しない。表示されたsubを4 Roleの入力へ使用し、推測値を使わない。
Claim確認はJWT署名検証の代替ではない。実際の署名検証は後のSTSが行う。

## 2. private入力ファイル

`.p4-artifacts/bootstrap-inputs.json`に以下の5キーだけを保存する。
AccountとRegionはこのJSONに追加せず、Guardが`.env.local`から取得する。

```json
{
  "oidc_provider_arn": "",
  "oidc_subjects": {
    "artifact": "<実際に確認したdev sub>",
    "plan": "<実際に確認したdev sub>",
    "deploy": "<実際に確認したdev sub>",
    "test": "<実際に確認したdev sub>"
  },
  "ses_identity_type": "domain",
  "ses_from_email": "<承認済み送信元メール>",
  "ses_domain": "<承認済みドメイン>"
}
```

既存のGitHub OIDC Providerを使用するときだけ明示ARNを指定する。空文字は新規作成であり、
既存Providerを自動検出・importしない。email Identityの場合はtypeを`email`にし、domainキーは空文字にする。
SESの存在・検証済み・送信可能性は別判定。閉鎖配備は実OTP成功の証拠にはならない。

## 3. bootstrap planとレビュー

短期認証を準備した端末で、AWS操作の明示承認後にだけゲートを設定する。
profileと環境変数Credentialを混在させない。SDKで解決した短期CredentialをTerraformにも渡す。

```powershell
$env:P4_AWS_EXECUTION_READY = 'true'
$env:P4_BOOTSTRAP_STATE_READY = 'true'
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py plan --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
```

成功statusは`bootstrap_planned`。`bootstrap-initial`は新規ディレクトリでなければならない。
生成物は`bootstrap.tfplan`、`binding.json`、`summary.json`、`review.private.json`。
summaryは数値等の限定表示であり、信頼policy・メール・Bucket設定のレビューを代替しない。
private reviewとbindingをローカルエディタで確認し、表示されたplan SHA-256を承認する。
レビュー後にファイル、ソース、lock、入力を変更した場合はそのplanを使用しない。

## 4. bootstrap applyと読戻し

private review後、同じhashを指定してapply前の検査を行える。

```powershell
$reviewedHash = Read-Host 'レビュー済みbootstrap plan SHA-256'
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py preflight --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1 --plan-hash $reviewedHash
```

成功statusは`bootstrap_preflight_passed`。preflightは操作lockと診断記録だけを作成し、
Terraform init/plan/apply、State更新、apply journal作成は行わない。
Git・構成・binding・承認hash・認証元・SDKのSTS Account・短期Credentialをapplyと同じ処理で確認する。
資源作成権限・quota・資源重複は保証しない。applyはpreflight結果を使い回さず再検査する。
apply開始済みや後続attemptが存在するplanはpreflightでも拒否する。

```powershell
$reviewedHash = Read-Host 'レビュー済みbootstrap plan SHA-256'
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py apply --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1 --plan-hash $reviewedHash
```

成功statusは`bootstrap_resources_verified`。apply開始・完了・読戻し完了を別ファイルに保存する。
読戻し失敗時に同じplanを再applyしない。apply完了記録がある場合は次だけを再実行する。

```powershell
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py verify --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
```

## 5. S3 State移行

以下の例は標準bootstrap実行器でbinding/apply/readbackが揃った通常run専用。
2026-09-23のrecovery runはこの条件を満たさず、そのまま`migrate`/`verify`へ渡してはいけない。
§5.1の未達条件を解決し、対象・入力・コマンドの別途明示承認を得るまで実行禁止。

```powershell
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py migrate --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py verify --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
```

最終statusは`bootstrap_state_migrated`。`migration-receipt.json`にVersionIdとlocal/remote hashが残る。
`pre-migration.tfstate`は原本backupとして残す。移行後のlocal Stateは運用に使用しない。
S3 Stateが存在する場合の通常移行は禁止。403を不存在と扱わない。

### 5.1 recoveryからのS3 State移行直前チェックリスト

#### 2026-09-23後続更新：設定修正と引継ぎadapter（未commit）

以下のA〜Fは最初の調査時点のチェックリスト。今回、その2つの技術的未達条件に対して
`backend/skills/p4/recovery_migration.py`を追加した。通常binding/apply journalを偽装せず、
復旧証跡を別のhash固定handoffで検証して既存`bootstrap_state.migrate_state`へ接続する。
実AWSで実行したのは`inspect`のみ。移行自体と移行後verifyは合成unit testのみであり、未実行。

canonical dev backendは次で固定する（実識別子はprivate HCL/handoffでのみ表示）。

| 項目 | canonical値・責務 |
|---|---|
| bucket | recovery Stateの`outputs.state_bucket.value`。同Stateの`aws_s3_bucket.storage["state"]` ID、bootstrap設計、dev実行器、AWS owner/Region/hardeningと照合済み |
| 命名規則 | `ai-interview-state-<承認Account>-<Region>`。名前だけで採用せず上記の証拠と一致が必要 |
| dev key / bootstrap key | `dev/terraform.tfstate` / `bootstrap/terraform.tfstate`。同bucketだが独立Stateであり混在禁止 |
| Region / workspace | `ap-northeast-1` / `default` |
| locking / versioning / 暗号化 | S3 native `use_lockfile=true` / Enabled必須 / `encrypt=true`、既存AES256 |
| Account所有主体 | ローカル設定とSTSで照合した専用dev Account。`allowed_account_ids`も固定 |
| 認証 | ローカルは既存短期認証、CIは既存dev OIDC Role。profile/role/credentialをHCLに保存しない |
| 管理境界 | bootstrapがbucket・hardening・CI IAM等を管理。devはdev keyへサービスStateを保存し、bucketを再作成しない |

`backend-dev.hcl`だけが旧固定名を使用していた。bootstrap設計・運用State出力・
`terraform_dev.bind_plan`/CI経路は既に一致していたため、Terraform資源構成・CI設定は変更せず、
Git管理対象のHCLから旧bucket名を除き、非秘密のpartial configurationにした。
実bucket/accountは`canonical_backend`/`backend_hcl`で生成するprivate HCLへ分離し、handoffでhash固定する。
空の`backend "s3" {}`はpartial configurationとして維持。古い`.terraform`metadataは変更していない。
将来の直接CLI利用はreview済みprivate HCLを`-backend-config`へ渡す。公開partial HCLだけでinitしない。
adapterのinspectはprivate HCLと公開partial双方の一致も拒否条件にする。

S3 native lockingは既存方式であり変更不要。公式v1.14仕様でも有効で、DynamoDB lockingは非推奨。
根拠：[HashiCorp S3 backend](https://developer.hashicorp.com/terraform/language/v1.14.x/backend/s3)。

引継ぎレビュー資料はprivateの`closeout-prepare-a4fb37116b4e4e938644928c197ab297`にある。
`recovery-handoff.private.json`はsource絶対path、Bの実lineage、serial 34、32 instance、State hash、
移行先、Account/Region/workspace、入力・旧review/preflight・apply/readback・normal planの
path/hashを固定する。`handoff-sha256.json`を人がレビューし、CLIに同じhashを渡す。
`recovery-before-migration.tfstate`は新規byte-for-byte backup、metadataは時刻/Git SHA/State識別情報付き。
このhash生成は移行承認ではない。準備途中の失敗成果物も削除していない。

adapterは通常bootstrapと同じlocal operation lockを将来の書込み時に取得し、再検証する。
read-only inspectはlockを作らず、残存を拒否する。他端末/CI非稼働の人による確認は別途必要。
remoteのHEADだけでなくbootstrap/dev双方のversions/delete markers/`.tflock`を列挙し、
1件でも存在・不明なら停止する。認証失敗を不存在扱いしない。

実行例はリポジトリルート基準（placeholderをprivate値へ置換する。今回はinspectのみ実行）。

```powershell
backend/.venv/Scripts/python.exe backend/skills/p4/recovery_migration.py inspect --handoff <private-handoff-path> --handoff-sha256 <reviewed-handoff-hash>
```

将来の移行は`-migrate-state`であり`-reconfigure`ではない。今回どちらも未実行。
既存エンジンは非対話・出力秘匿でコピーするため内部に`-force-copy`を使用する。
adapterはデフォルトで移行を拒否し、**人がその自動yesの意味を理解して別途承認した場合だけ**
`--approve-force-copy`を受け付ける。通常は使用しない方針を維持し、この例外を承認しない場合は
対話確認と秘密出力を両立する別経路のレビューが必要である。
根拠：[HashiCorp init：migration/reconfigure/force-copy](https://developer.hashicorp.com/terraform/cli/commands/init)。

```powershell
# 表示のみ。clean main・新commit CI成功・全ゲートとforce-copy例外の明示承認後に限る。
backend/.venv/Scripts/python.exe backend/skills/p4/recovery_migration.py migrate --handoff <private-handoff-path> --handoff-sha256 <reviewed-handoff-hash> --approve-force-copy
# 将来の移行後にだけ実行。normal planは保存・検証するがapplyしない。
backend/.venv/Scripts/python.exe backend/skills/p4/recovery_migration.py verify --handoff <private-handoff-path> --handoff-sha256 <reviewed-handoff-hash>
```

移行は専用handoffのmigration-attemptを新規作成し、再実行・resumeを拒否する。
verifyはAWS読戻し、S3 metadata、VersionId指定State、backend state pull、全resource/ID/outputs構造一致、
保存normal planのno-op・driftなし、plan前後のremote VersionId/bytes不変を確認してからreceiptを作る。
差分・部分失敗ではreceiptを成功扱いにせず、既存State/plan/journalを残して停止する。
verify途中失敗でplanが残った場合も自動上書き/再試行をしない。人による診断・再開設計が必要。

**現在の総合判定はNOT READY。** 新コード/資料が未commitで対象変更のCI成功がなく、
handoffとforce-copy例外の人の承認、実行直前の短期認証/排他/書込み権限の最終確認が残る。
新コードのclean-main制御を迂回して今回移行してはいけない。
rollbackはFの停止・保全方針を維持し、remote削除・state push・旧State復元・
`-reconfigure`を自動実行しない。remoteが一致していても再コピーしない。

以下は2026-09-23の**初回準備時点の履歴**。後続更新で変更された条件は上記を優先する。
初回は準備・read-only照合だけで停止し、移行用Stateコピー、backend宣言追加、
`init -migrate-state`/`init -reconfigure`、applyは行っていない。
チェック欄は**実行直前の再検査用**であり、現時点で一括して完了にしない。
観測証拠はP4_VERIFICATION.mdの最新節とそのprivate参照先を使用する。

#### A. 移行元・移行先の固定

- [ ] 移行元はcanonical recoveryの`run/terraform.tfstate`、lineage B、serial 34、32 instance。
- [ ] 旧bootstrap原本のserial 33、P4 lineage A、旧attempt、dev Stateを選択していない。
- [ ] SHA-256、全address・ID・outputsが復旧後readback/normal plan記録と一致する。
  lineageはState JSONの`lineage`、serialは`serial`、instance数は各resourceの`instances`から確認し、
  比較結果だけを公開する。State本文はprivateでのみ扱う。
- [ ] default workspace、対象Account/Region/bucketをprivate設定と照合し、別workspaceを作成しない。
- [ ] bootstrap keyは`bootstrap/terraform.tfstate`。dev用`dev/terraform.tfstate`と混同しない。
- [ ] `terraform/environments/dev/backend-dev.hcl`の意図を確認する。今回読取時はdev key、
  Region一致、`encrypt=true`/`use_lockfile=true`だが、bucketが確認済みState bucketと不一致。
  実値を転記せず、今回は設定を変更しない。bootstrap用設定として流用しない。
- [ ] 対象keyと`.tflock`の現object、全Version、delete markerを再確認する。
  今回のread-only列挙では両keyともversion/delete markerは0。403や読取不能を不存在扱いしない。

#### B. S3設定・locking・認証・排他

- [ ] versioning Enabled、暗号化、Public Access Block、TLS拒否の対象/内容が期待どおり。
  今回は既存bucketのEnabled/AES256/全PAB/TLS拒否の存在を確認した。実行直前に再読戻しする。
- [ ] Terraform 1.14.9と承認済みlockfile/Providerを維持する。recoveryのAWS Providerは6.64.0。
  offlineの別rootのProviderを理由にrecoveryをupgradeしない。
- [ ] `use_lockfile=true`によるS3 native lockingを使い、新しいDynamoDB lock tableを作成しない。
- [ ] State prefixのListBucket、State本体GetObject/PutObject、`.tflock`のGetObject/PutObject/DeleteObject、
  VersionId照合用のGetObjectVersion/versions列挙権限を確認する。State本体のDeleteObjectは不要。
  今回のread-only成功は書込み/lock権限の実証ではない。確認だけのために試し書きしない。
- [ ] 短期認証の有効期限とSTS Account/Regionを再確認。Credentialはbackend設定へ書かない。
- [ ] 一人・一端末、他clone/CI/端末からの並行操作なしを人が確認する。
- [ ] local/remote lockの残存なし。残存や結果不明なら自動解除せず停止する。

locking/権限の根拠：[HashiCorp S3 backend（v1.14.x）](https://developer.hashicorp.com/terraform/language/v1.14.x/backend/s3)。
VersionIdによる世代保全の根拠：[AWS S3 Versioning](https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html)。

#### C. recovery記録と既存移行実行器の接続（現在のブロッカー）

`backend/skills/p4/bootstrap_state.py`のoperation guard、binding検証、migrate/verifyの記録配置を
復旧経路と照合した。以下は同義ではなく、ファイルのコピー/改名で成功記録を作ってはいけない。

| 通常実行器の前提 | recoveryの現状 | 移行前に必要なこと |
|---|---|---|
| attemptの`binding.json`、保存bootstrap plan、private review | recovery runに標準bindingなし。別review/preflightに入力/構成hashあり | 正規の引継ぎ設計・offline試験・別レビュー |
| 同じattemptの`apply-completed.json` | 別`approved-refresh-execution-*`に承認済みrefresh-only完了あり | 通常bootstrap成功と偽装せずState-only復旧として関係を検証 |
| `readback-completed.json`とbindingのplan hash | 復旧専用`readback-completed.private.json` | 標準完全読戻しの必須項目と照合し、不足を明示 |
| 入力・構成・Git SHA・現在Stateの一貫したbinding | 新recovery入力とB/34 State、旧attempt入力/記録は保存 | 新旧入力やSHAをすり替えず承認対象を固定 |
| 移行journal/receipt | 未作成 | 接続検証後、承認された実行でのみ生成 |

- [ ] 上表の対応を追跡可能にし、通常binding・旧journalを改変していない。
- [ ] 資料をcommitする場合の新SHAと既存復旧SHAの関係も検証する。旧bindingを新SHAへ書き換えない。
- [ ] 既存実装の`migrate --resume`は条件付きで`init -reconfigure`を使うため、今回の禁止下では起動しない。
  再開が必要なら、この内部操作を含めた対応範囲を別レビュー・明示承認へ提示する。
- [ ] 未実装/未試験の接続が残る間は「移行準備完了」としない。

今回は接続のためだけの実行器改造、通常bootstrapの再apply、新attempt作成を行わない。

#### D. 移行直前バックアップと承認対象

- [ ] serial 34の最新Stateを新規private保存先へbyte-for-byte保全する手順・対象が承認されている。
  今回の準備では移行用Stateコピーを作っていない。既存serial 33 backupを代用しない。
- [ ] hash、lineage、serial、instance数、timestamp、Git SHAを記録し、読戻して一致を確認する。
- [ ] backend metadata、構成/lockfile、新recovery入力、関連journalも保全対象を固定する。
  Credentialを収集せず、旧証跡を上書きしない。
- [ ] cleanな対象commit、HEADとremote main、入力hash、移行先Account/bucket/key/Region、
  実行run、コマンドと内部操作、停止条件を人へ提示し、明示承認を得る。
- [ ] 復旧済みrefresh-only planの承認を、移行・normal apply・CI配備の承認として流用していない。

#### E. 承認後の手順（今回は実行しない）

1. A〜Dを再検査する。不一致があれば開始しない。
2. 接続レビュー済みの承認runだけにS3 backend設定を適用する。
3. 承認された`terraform init -input=false -lockfile=readonly -migrate-state`経路を一度だけ実行する。
   既存実装は加えて`-force-copy`とbucket/key/region/allowed_account_ids/encrypt/use_lockfileを渡す。
   `-force-copy`はStateコピー確認へ自動でyesを答え、`-migrate-state`も有効にする指定であり、
   内容検証や上書き安全性を保証しない。対象が確定しremote不存在を確認した承認経路に限定する。
   根拠：[HashiCorp terraform init](https://developer.hashicorp.com/terraform/cli/commands/init)。
4. 移行先のVersionIdと暗号化を取得し、そのVersionId指定でStateをprivateへ読み戻す。
   backend経由の`terraform state pull`でも比較する（既存実装はpull後にVersion検証する）。
5. 生バイトSHA-256と構造一致を分けて照合する。lineage、serial、全32 instanceのaddress/ID/属性、
   outputsを比較する。既存実装のState identity比較も確認し、serial差異を「移行だから正常」と黙認しない。
   予期しない差異は理由が確定するまで停止する。
6. 移行後normal planを新規private保存し、add/change/destroy/replace/outputs差分/driftすべて0を確認する。
   このplanはapplyしない。Stateの前後hashも記録する。
7. VersionId、local/remote hash、構造比較、読戻し・no-op結果を承認された既存receipt経路へ記録する。
8. 成功後の運用対象をremoteへ固定し、保存済みlocal Stateから運用しない。local証跡は削除しない。

#### F. 失敗・再開・rollback境界

| 観測 | 対応 |
|---|---|
| 開始前に不一致 | 実行しない |
| remote不存在、localと直前backup一致 | 再開候補として保全。再開の内部操作を含む明示承認が必要 |
| remote存在、承認backupと内容一致 | 再コピーせず、実行記録との対応・VersionId・読戻し検証を進める |
| remote存在、内容不一致 | 停止。remote上書き・local復元をしない |
| remote読取不能、結果不明 | 停止。不在扱い・再移行をしない |
| 移行後planに差分 | applyせず停止。過去Stateへ戻して差分を消さない |

これは停止・再開条件であり、無条件復元手順ではない。`-reconfigure`、remote削除、State push、
旧State復元を自動rollbackとして使わない。Versioningが有効でも復元操作は別途承認が必要。

## 6. 中断・失敗からの再開

以下は通常bootstrap run向けの既存手順。復旧完了したB/34 runには§5.1の制限を優先し、
旧partial applyからのreplan例や`--resume`を流用しない。

```powershell
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py inspect --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
```

| 観測 | 許可する次操作 | 禁止する操作 |
|---|---|---|
| apply結果不明・Stateなし | 停止して個別調査 | 自動再作成、推測import、同じplan再apply |
| 部分apply・有効なStateあり | 次attemptのreplan、再レビュー | 旧attemptの記録削除 |
| apply完了・読戻し失敗 | verify | 再apply |
| remoteがbackupと一致 | verify | 再コピー、local運用 |
| remote不存在・localとbackup一致 | migrate --resume | 通常migrateの強制再実行 |
| remote不一致・読取り不能・State破損 | 停止して保全 | 上書き、cleanup |

部分applyの例：

```powershell
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py replan --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 2
```

新成果物は`attempts/0002`に保存される。新hashをレビュー後、同じrootと`--attempt 2`でapplyする。
以後のinspect/migrate/verifyも、applyしたattempt番号を使用する。入力・Terraform構成の変更を伴う修復は自動対応しない。

### 診断記録と認証失敗

実行器はTerraform stdout/stderrを`<run>/diagnostics/<UUID>/`へ直接保存する。
ファイルは新規作成限定で、`context.json`、連番の`*.stdout.private`・`*.stderr.private`・
`*-result.json`、最後の`outcome.json`を作る。outcome欠落は処理未完了であり成功を意味しない。
初期Guardが診断先作成前に停止した場合はdiagnostic_idがnullとなり、記録は作成されない。

Windowsでは新規UUIDディレクトリの継承を無効化し、実行ユーザー・SYSTEM・AdministratorsのSIDに
限定して設定・読戻し検査する。POSIXではディレクトリ0700、ファイル0600を使用する。
既存runのACLは変更しない。本人限定アクセスの確保に失敗したらTerraformを起動しない。
診断先のsymlink/junction、既存ファイル上書きを拒否する。記録失敗時もjournal・診断先を削除しない。

公開JSONは従来のstatus/failure/next_operationにstage/reason_code/diagnostic_idを追加する。
Terraformの非ゼロ終了時はreturn_codeも返す。原因の本文はprivateエディタで確認する。
診断にはメール、資源識別子、Stateなどが含まれ得る。チャット、CIログ、公開artifactへ貼らない。
環境変数・Credential・SSO cacheは診断metadataに転記しない。生のTerraform出力が秘密情報を
含まないことは保証しないため、TF_LOG等の既存禁止は維持する。

| reason_code | 対応 |
|---|---|
| MixedCredentialSources / PartialCredentials / CredentialProfileConflict | Profileと環境変数Credentialの競合・不足を解消する。値を表示しない |
| SsoTokenUnavailable | 実際にSSO方式のProfileの場合、実行者が既存SSOへ再ログインする |
| AwsAuthenticationRejected / AwsConnectionFailed / AwsIdentityUnavailable | Credential有効性・接続・SDK側の認証を確認する。CLIのSTS成功だけで代用しない |
| AwsAccountMismatch / ShortTermCredentialsRequired | 対象Account・短期Credentialの前提を修正する |
| TerraformNonZeroExit / TerraformStartFailed | stageとprivate stderrを確認する。apply開始済みなら再apply禁止、inspectへ |
| DiagnosticPermissionsFailed / DiagnosticStorageFailed | 診断保存先を調査する。apply開始済みなら結果不明としてjournalを保持する |
| BootstrapAttemptIncomplete / NewBootstrapAttemptRequired | 不完全または既存attemptを個別調査する。削除・上書き・飛び番での自動再開は禁止 |

`apply-attempt.json`が存在しなければ開始前の停止。ただし認証・binding等の問題を解消し、
再検査するまでapplyを繰り返さない。存在すれば完了記録の有無に従ってinspect/verifyへ分岐する。
過去の実行器が破棄したエラー本文は、この変更では復元できない。

### 診断コード変更後の明示的SHA引継ぎ

診断修正をレビューし、別途承認されたcommit/pushでcleanなmainへ反映した後に限る。
旧attemptのbinding/plan/journalを新SHAへ書き換えない。
`--previous-source-sha`はreplan専用であり、旧bindingの完全なSHAを指定する。

```powershell
$previousSha = Read-Host '直前attemptのbindingで確認した旧source SHA'
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py replan --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial-20260918-01 --attempt 5 --previous-source-sha $previousSha
```

上のattempt 5は、attempt 4が部分applyで、5がまだ存在しない場合だけの例。
旧SHAが現HEADの祖先であること、旧commit/現commitのTerraform構成・lockfile一致、
作業ファイル/run/bindingのhash一致、入力・Account・Region・Terraform版・backend・State key一致を要求する。
Git blob同士を比較してWindows改行変換を考慮するが、作業ファイルとbindingのhash一致条件は緩めない。
apply開始journalと旧plan hashの一致、完了記録なし、有効なlocal State、移行未開始、remote State不在を確認する。
403などは不在扱いしない。祖先関係はコードレビューの代替ではない。

新bindingはv2で、直前attempt・旧SHA・旧bindingファイルのhashをpredecessorへ記録する。
v1も読取り可能で旧ファイルを変換しない。apply/preflightでもpredecessorを照合する。
旧planの承認は引き継がず、新planのprivate review → preflight → hash承認付きapplyを行う。
構成や入力変更が必要ならこの引継ぎは拒否され、別の復旧計画が必要となる。

replan途中失敗で次attemptが残った場合は不完全なまま保全する。自動削除・再plan上書き・
飛び番再開は提供しない。診断記録を確認して個別に復旧を計画する。

移行再開の例：

```powershell
.\.venv\Scripts\python.exe skills/p4/bootstrap_state.py migrate --resume --inputs ../.p4-artifacts/bootstrap-inputs.json --directory ../.p4-artifacts/bootstrap-initial --attempt 1
```

remote不存在とbackup一致を再確認した場合だけ、途中で変化したbackend metadataをlocalへ再初期化して移行を再開する。
移行済みなら再コピーせずverifyへ進む。Stateの消失・相違は自動修復しない。

`bootstrap-operation.lock`残存時は自動解除しない。実行中のPython/Terraformプロセスがないこと、
他端末操作がないこと、journalとlocal/backupをprivate領域で確認する。確認記録を別名で保全してから
当該lockだけを退避し、inspectを実行する。Stateやrunディレクトリを一括削除しない。

## 7. CI設定

### AWS非接続CIの検証と障害切り分け

`P4 offline infrastructure and package checks`のterraform/packageが同じcommitで成功したことを
確認してから実AWSの再開準備へ進む。Node.js非推奨・runner移行予告と、非ゼロ終了の原因は区別する。

Terraform検証はGit管理された構成を新規runner一時領域へコピーする。実値tfvars・State・
既存`.terraform`はコピーしない。`terraform get`でlocal moduleを登録した後、公式registryの
`providers lock -platform=linux_amd64`でコピーのチェックサムを補完する。
provider集合・version・constraints一致と既存hash保持を構造検査し、hash追加だけを許可する。
その後backendなし・lockfile readonlyのinit/validateとmock testを行う。
暗黙のCLI設定・provider cache・AWS認証は子プロセスへ引き継がない。
元構成は処理終了時（失敗時も）に再照合する。元lockfile、既存bootstrap run、SHA引継ぎ条件は変更しない。
CI用コピーを実plan/applyに流用しない。registry取得失敗や補完後の不一致は検証失敗として扱う。

package失敗はstderrのJSONで`failure=PackageBuildFailed`と固定`stage`/`reason_code`を返す。
未知例外は`UnexpectedPackageBuildFailure`となり、例外本文・環境変数・ファイル内容は出さない。
固定依存annotated-typesの`annotated_types/test_cases.py`だけは非runtimeファイルとしてZIPから除外する。
その他のtestファイル・危険ファイルの拒否、依存version、CPython 3.14 Linux x86_64検査は維持する。
ZIP生成失敗時は展開/importへ進まない。manifest生成失敗を成功扱いせず、再試行は新規出力先を使う。
展開ZIPからのhandler importと質問データ読込みはsocket接続禁止で実行し、読込み元も確認する。
WindowsでのLinux wheel ZIP生成はLinux import成功の代用にしない。

明示承認後、dev Environmentに`AWS_DEV_ACCOUNT_ID`、`P4_OIDC_SUBJECT`、
`P4_AWS_EXECUTION_READY=true`、`P4_DEPLOY_INPUTS`を設定する。Regionは東京に固定。
`P4_DEPLOY_INPUTS`は以下のキーだけとし、artifact情報はCIが生成するため追加しない。

```json
{
  "log_usage": "developer",
  "boundary_arn": "arn:aws:iam::<Account>:policy/ai-interview-runtime-boundary",
  "ses_email": "<承認済み送信元>",
  "ses_identity_arn": "arn:aws:ses:ap-northeast-1:<Account>:identity/<承認済みIdentity>",
  "alarm_email": "<承認済み通知先>",
  "jpy_per_usd": "160",
  "budget_rate_date": "2026-09-17",
  "worker_enabled": false,
  "streams_enabled": false,
  "scheduler_enabled": false,
  "api_enabled": false
}
```

初回実行器は全フラグfalseを要求する。有効化は今回の手順に含まれない。

## 8. CI plan → privateレビュー → apply

1. Actionsの **P4 manual dev plan or saved-plan apply** をmain、operation=`plan`で実行する。
2. Backend/static/package jobの成功を確認する。Linux ZIP importがAWS認証前に成功していること。
3. run ID、attempt、main SHA、plan hashを記録する。
4. 承認済みの読取り権限でartifact Bucketの`plans/<run>/<attempt>/envelope.json`を確認する。
5. envelopeが指定するVersionIdのplan・binding・private reviewをprivate端末へ取得する。
   ファイル内容をCIログへ出さず、非数値差分もレビューし、plan hashを承認する。
6. 同じworkflowをoperation=`apply`、`plan_run_id=<元run>`、`plan_hash=<承認hash>`で実行する。
7. `applied_readback_verified`とprivateの`deployment.json`を確認する。

apply内で再planしない。Stateが古ければ失敗し、新planとレビューが必要。
元planの`apply-started.json`だけがある場合は結果不明として再applyを拒否する。
`apply-completed.json`がある場合、同じ入力で再実行しても読戻しだけを行う。
mainのSHAが変わった場合は旧runを自動流用しない。

配備manifestはv2で、API閉鎖・全mapping停止・Scheduler停止を承認入力と照合する。
読戻しは2秒間隔・60秒期限。期限超過は失敗であり、applyを繰り返す理由にしない。

## 9. 終了後

### Canonical bootstrap Stateの更新保守

初期構築・復旧migration完了後のIAM最小修正は、新規の
[`bootstrap_maintenance.py`保守手順](P4_BOOTSTRAP_MAINTENANCE.md)を使う。
初期構築器のlocal State plan/replan、旧recovery runの上書き、公開bootstrap rootからの
直接Planを流用しない。read-only inspect、正式Planのみ、実plan SHA指定Applyを分離する。
今回の実装・mock/CI成功はmain mergeやAWS書込みの承認ではない。

正式saved Planが生成済みで監査だけが停止した場合は、
[saved Plan監査復旧](P4_BOOTSTRAP_AUDIT_RECOVERY.md)を使う。元のPlan source SHAと新監査revisionを
別々に固定し、旧Plan/失敗journalを保持する。正式復旧・binding生成・Applyは別承認。
通常Planの再実行、元descriptorのsource書換え、ledger削除で回避しない。

private成果物を保持し、実行ゲートを無効へ戻す。破壊的cleanupは行わない。
結果は「閉鎖状態dev配備」として記録し、P4完了・公開可能・OTP/通知到達成功と記載しない。
実DB、IAM smoke、段階的有効化、AU/AS、運用試験は別の明示承認と実機証拠を必要とする。


## P4 2026-10-09 コスト・ログ変更の配備前確認

現在の実装はmanifest **schema4**（2/3の旧証跡もそのまま読める）。上のschema2／旧Alarm数は当時の記録で、新planの期待値ではない。実装とWindows手順は引き継ぎを参照。

- 新dev入力は`log_usage`必須。開発専用`developer`=3日、実利用者利用`customer`=14日を明示する。module省略時はcustomer14日、test root省略時はdeveloper3日。将来prodはcustomerを指定する（prod rootは未作成）。Terraformは実際の利用者を自動識別できないため、公開前に承認入力と用途を照合する。
- API/Admin/Worker/Dispatcher/HTTPアクセスの5group名/addressを維持。正式terraform_dev runnerはState用途・plan・apply直前を照合し、14→3その他短縮をP4_LOG_RETENTION_APPROVAL_PATH/SHA256のprivate承認とincidents/support/audit保全資料で検証する。資料やrunner配置がない場合は短縮拒否。replace/destroy/rename/address変更禁止。
- developer dev17件／18参照、customer21件／23参照、dev閉鎖0。test39件／43参照を保持。bool confirmed=trueだけの閉鎖は拒否。private証跡path/hash、State/Account/Region/run/manifest一致、独立drain承認・15分TTLとtest_closure_apply.pyのpreapply guardを必須とする。再開は4入口falseで39復元/readbackを先行。
- test閉鎖は既存dev Closureのwhitelistへ混入しない。監視を残して入口を閉じる→全writer/queue/DLQ/WorkIndexのdrainと障害解消→新鮮なprivate証跡とStateを確認→Alarmだけの削除saved planを別レビュー・承認する。削除Lambda/新Scheduler/無条件destroyを作らない。
- Phase 2のPythonは新しい正式Artifactが必要。旧`upload_existing.approval.json`をP4新ZIPの承認に流用しない。CIのmain制限／WIF制限を維持し、branchをmainへ無断mergeしない。
- 保持・新Artifactの基盤変更を既存Enablement/Closure saved planへ混ぜない。Closureは4update＋明示承認Alarm delete以外no-op、最新Artifact/version/alias保持、partial failure時停止を維持する。
- 今回のCloud許可はGit pushまで。AWS read/planはWindowsで、AWS write/upload/apply/Enablement/Closureはそれぞれ別途許可を確認する。
