# Homebrew setup helper

The Tap Formula installs only the Apple Silicon setup command. The same release installer serves direct installation and Homebrew. Once the Tap and release asset are available, install the helper and run `colvia-setup` under your normal macOS account.

`brew upgrade` and `brew uninstall` manage the helper. To update Colvia, run `colvia-setup`, or check for an update in a Colvia session and approve it there. Follow the [Colvia maintenance guide](../../manual/en/maintenance.md#uninstall) to remove the product and keep your records.

To choose the optional first-connection guide after an unattended install, run
`"$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer`.
It explains the two user skill folders before asking. For product removal,
follow the Colvia removal preview for owned guide files before removing the helper.

## Prepare and verify a release

Use the selected release's `SUPPLY-PINS.json` and the exact `install-macos-arm64.sh` from its direct installation inputs. Run from the source root. Set `RELEASE` to the prepared release directory outside the checkout and `FORMULA` to a new output path there. Check the generator exit status before using the file.

~~~sh
python3 scripts/homebrew/prepare.py \
  --pins "$RELEASE/SUPPLY-PINS.json" \
  --installer "$RELEASE/direct-install/install-macos-arm64.sh" > "$FORMULA"
python3 scripts/homebrew/prepare.py \
  --pins "$RELEASE/SUPPLY-PINS.json" \
  --installer "$RELEASE/direct-install/install-macos-arm64.sh" --check "$FORMULA"
ruby -c "$FORMULA"
python3 -B scripts/homebrew/test_prepare.py
~~~

The Formula URL names the exact release tag on `colvia/downloads` and its SHA-256 covers the installer script. The installer in turn names the hash-qualified ZIP on the official Pages target channel. The generator checks both pins locally and accepts no alternate origin. Keep any test-only Formula outside the publishable inputs. Ruby syntax does not exercise the Formula. In the Tap qualification environment run `brew audit` and `brew test` on the Formula, including its expected invalid-option diagnostic and exit code 2. Before making the Tap available, check that an anonymous download of the tagged installer yields the pinned bytes. The installer performs the existing signed-release verification when a user runs it.

## 한국어

Apple Silicon Mac에서 Homebrew는 `colvia-setup` 명령만 설치·갱신·제거합니다. Tap과 릴리스 자산이 준비되면 평소 쓰는 macOS 계정에서 도우미를 설치하고 `colvia-setup`을 실행하세요. Colvia를 갱신하려면 이 명령을 다시 실행하거나 Colvia 세션에서 갱신을 확인한 뒤 승인하세요. 기록을 남기고 제품을 제거하려면 [Colvia 관리 안내](../../manual/ko/maintenance.md#uninstall)를 따르세요.

출시 준비에는 같은 릴리스에서 고정한 `SUPPLY-PINS.json`과 직접 설치기 `install-macos-arm64.sh`를 사용하세요. 위 명령으로 Formula를 만들고 다시 대조한 뒤 Ruby 문법을 확인하세요. Tap 검증 환경에서 별도로 `brew audit`과 `brew test`를 실행해 잘못된 옵션에 대한 안내와 종료 코드 2까지 확인하세요. 공개 전에는 버전이 명시된 릴리스 주소에서 로그인 없이 받은 설치기의 SHA-256도 대조하세요.

무인 설치 뒤 첫 연결 안내를 선택하려면 `"$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer`를 실행하세요. 두 사용자 Skill 위치를 확인한 뒤 선택할 수 있습니다. 도우미를 제거하기 전에 Colvia 제거 미리보기에서 Colvia가 관리하는 안내 파일을 확인하세요.
