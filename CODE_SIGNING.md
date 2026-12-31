# Code signing policy

> **Status:** an application to SignPath Foundation has been submitted and is under review. **Current Windows packages are not signed**, so Windows may show an "unknown publisher" warning. Until then, verify downloads with the `.sha256` files published in every release.

Once the application is approved: free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What will be signed

Only `bham.exe`, built by [GitHub Actions](https://github.com/Molonverona/BHAM/actions) from the source code in this repository. The same file goes into the portable archive and the installer. Third-party components are never signed by this project.

## Roles

BHAM is maintained by one person.

- Committers and reviewers: [Molonverona](https://github.com/Molonverona)
- Approvers: [Molonverona](https://github.com/Molonverona)

Changes proposed by others are reviewed before they are merged. Every signing request is approved manually, and a release is published only after all automated tests pass on Windows and Linux.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. There is no telemetry, and plant data stays on the PC running BHAM.

Network activity happens only when the user asks for it:

| Action | Contacted |
|---|---|
| Scanning, reading or writing devices | The devices and networks chosen by the user |
| Opening BHAM from a tablet or phone | The local network, with an access token |
| Installing external components or checking for updates | npcap.com, wireshark.org, Windows Update for drivers |
| Searching for a device datasheet | Google, with the device details, in the user's browser |
| Opening the API pages `/docs` and `/redoc` | The public servers hosting the viewer's scripts and fonts |
| First start from source code | python.org and PyPI, to install Python libraries |

Npcap and Wireshark are independent products with their own terms: [Npcap](https://npcap.com), [Wireshark](https://www.wireshark.org).

## System changes and uninstallation

The firewall rule, Npcap, drivers and Wireshark are installed only after confirmation.

- **Windows installer**: Settings › Apps › BHAM › Uninstall. The firewall rule is removed too.
- **Windows portable**: delete the folder.
- **Debian / Ubuntu**: `sudo apt remove bham`
- **Linux script**: `sudo rm -f /usr/local/bin/bham /etc/systemd/system/bham.service /usr/share/applications/bham.desktop`

Projects and logs are kept in `%LOCALAPPDATA%\BHAM` on Windows and `~/.local/share/bham` on Linux: delete that folder to remove them. External components are uninstalled separately from the system settings.

## Reporting a problem

If a file claiming to be BHAM looks suspicious, [open an issue](https://github.com/Molonverona/BHAM/issues). Violations concerning a signed file can also be reported to support@signpath.io.
