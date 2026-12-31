# Homebrew setup helper

This guide is for maintainers preparing the Apple Silicon setup helper. The proposed Formula uses the same installer as the direct download. Tap publication requires separate approval after installation testing.

`brew upgrade` and `brew uninstall` manage the helper. To update Colvia, run `colvia-setup`, or check for an update in a Colvia session and approve it there. Follow the [Colvia maintenance guide](../../manual/en/maintenance.md#uninstall) to remove the product and keep your records.

To choose the optional first-connection guide after an unattended install, run
`"$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer`.
It explains the two user skill folders before asking. For product removal,
follow the Colvia removal preview for owned guide files before removing the helper.

## Prepare and verify a release

Start with a published release from 0.7.1 onward. Release 0.7.0 has no macOS installer attachment. Use `--check` with the original pins and installer to compare an existing pre-0.7.1 Formula. Generating a new Formula always requires a checksum list that includes both macOS files. Download `install-macos-arm64.sh` and `SHA256SUMS.txt` anonymously from the same tag under `https://github.com/colvia/downloads/releases/download/v<version>/`. Verify both against the approved release manifest. Keep the independently prepared `SUPPLY-PINS.json` for that version.

Set `RELEASE` to the directory containing those three files outside the checkout and `FORMULA` to a new output path there. Run from the source root. Stop if any command fails.

~~~sh
python3 scripts/homebrew/prepare.py \
  --pins "$RELEASE/SUPPLY-PINS.json" \
  --checksums "$RELEASE/SHA256SUMS.txt" \
  --installer "$RELEASE/install-macos-arm64.sh" > "$FORMULA"
python3 scripts/homebrew/prepare.py \
  --pins "$RELEASE/SUPPLY-PINS.json" \
  --checksums "$RELEASE/SHA256SUMS.txt" \
  --installer "$RELEASE/install-macos-arm64.sh" --check "$FORMULA"
ruby -c "$FORMULA"
python3 -B scripts/homebrew/test_prepare.py
~~~

The Formula URL names the exact release tag on `colvia/downloads` and its SHA-256 covers the installer script. The installer in turn names the hash-qualified ZIP on the official Pages target channel. The generator compares the installer and macOS ZIP digests in the checksum list with the supply pins. It checks the installer bytes and the fixed Preview target URL locally. Keep any test-only Formula outside the publishable inputs. Ruby syntax does not exercise the Formula. In the Tap qualification environment run `brew audit` and `brew test` on the Formula, including its expected invalid-option diagnostic and exit code 2. Before making the Tap available, check that an anonymous download of the tagged installer yields the pinned bytes. The installer performs the existing signed-release verification when a user runs it.

## 한국어

Apple Silicon Mac에서 Homebrew는 `colvia-setup` 명령만 설치·갱신·제거합니다. Colvia를 갱신하려면 이 명령을 다시 실행하거나 Colvia 세션에서 갱신을 확인한 뒤 승인하세요. 기록을 남기고 제품을 제거하려면 [Colvia 관리 안내](../../manual/ko/maintenance.md#uninstall)를 따르세요.

출시 준비에는 같은 릴리스에서 고정한 `SUPPLY-PINS.json`과 `SHA256SUMS.txt`, `install-macos-arm64.sh`를 사용하세요. 위 명령으로 Formula를 만들고 다시 대조한 뒤 Ruby 문법을 확인하세요. Tap 검증 환경에서 별도로 `brew audit`과 `brew test`를 실행해 잘못된 옵션에 대한 안내와 종료 코드 2까지 확인하세요. 공개 전에는 버전이 명시된 릴리스 주소에서 로그인 없이 받은 설치기의 SHA-256도 대조하세요.

무인 설치 뒤 첫 연결 안내를 선택하려면 `"$HOME/Library/Application Support/Colvia/bin/colvia-manage" agent-skills offer`를 실행하세요. 두 사용자 Skill 위치를 확인한 뒤 선택할 수 있습니다. 도우미를 제거하기 전에 Colvia 제거 미리보기에서 Colvia가 관리하는 안내 파일을 확인하세요.
