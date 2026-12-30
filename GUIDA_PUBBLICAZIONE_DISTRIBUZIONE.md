# 📘 BHAM – Manuale Unico di Pubblicazione, Distribuzione & Manutenzione

> **Documento Unificato per Giuliano / BacsHelp**  
> Raccoglie in un unico riferimento pratico tutte le istruzioni, i comandi e le configurazioni per pubblicare BHAM su GitHub, renderlo distribuibile a livello globale tramite **WinGet** e distribuirlo per Linux tramite il dominio **`www.bacshelp.com`**.

---

> **Stato al 2026-12-30 (v1.6.1)**
> - Repository: `https://github.com/Molonverona/BHAM`.
> - **WinGet: non pubblicato.** Il pacchetto non è nel catalogo Microsoft e il workflow non invia nulla: genera solo il manifest con l'hash reale, allegato alla release, da proporre a mano.
> - **`bacshelp.com/bham/…`: non attivo.** Gli indirizzi della Fase 5 sono una proposta. Il comando Linux funzionante usa GitHub (Fase 4).
> - La firma SignPath viene richiesta a ogni release: controllare nel log del workflow che sia andata a buon fine.

---

## Schema Generale di Distribuzione

```text
       ┌────────────────────────────────────────────────────────┐
       │     TU (Sviluppo / Rilascio)                           │
       │     - 1-Click da browser GitHub                        │
       │       OPPURE 1 comando locale: ./scripts/release.sh    │
       └──────────────────────────┬─────────────────────────────┘
                                  │
                                  ▼
       ┌────────────────────────────────────────────────────────┐
       │     GitHub Cloud (Automazione GitHub Actions)          │
       │     - Avanza versione (SemVer) e aggiorna i manifesti  │
       │     - Compila Windows x64 Standalone (PyInstaller)     │
       │     - Compila Linux x64 Standalone + Pacchetto .deb    │
       │     - Calcola Checksum SHA256 ufficiali                │
       │     - Crea GitHub Release con Changelog automatico     │
       └──────────────┬──────────────────────────┬──────────────┘
                      │                          │
                      ▼                          ▼
       ┌──────────────────────────────┐  ┌──────────────────────────────┐
       │   WinGet (Microsoft Store)   │  │   www.bacshelp.com           │
       │   (non ancora pubblicato)    │  │   - One-Line Linux Installer │
       │   Una volta approvato da     │  │   - Download permanenti      │
       │   Microsoft:                 │  │   - Manuale su sottodominio  │
       │   winget install BacsHelp.BHAM│ │     bham.bacshelp.com        │
       └──────────────┬───────────────┘  └──────────────┬───────────────┘
                      │                                 │
                      ▼                                 ▼
       ┌────────────────────────────────────────────────────────────────┐
       │   TECNICI & SYSTEM INTEGRATOR IN CANTIERE                      │
       │   Windows: installer o portable da GitHub Releases             │
       │   Linux:   .deb, tar.gz o scripts/install.sh da GitHub         │
       └────────────────────────────────────────────────────────────────┘
```

---

## Indice dei Passaggi Operativi

1. [Fase 1: Primo Push del Progetto su GitHub](#fase-1-primo-push-del-progetto-su-github)
2. [Fase 2: Configurazione GitHub (Permessi & Token WinGet Automatico)](#fase-2-configurazione-github-permessi--token-winget-automatico)
3. [Fase 3: Rilascio Ufficiale di una Versione](#fase-3-rilascio-ufficiale-di-una-versione)
4. [Fase 4: Come i Tecnici Installeranno il Software](#fase-4-come-i-tecnici-installeranno-il-software)
5. [Fase 5: Sfruttare al Massimo www.bacshelp.com](#fase-5-sfruttare-al-massimo-wwwbacshelpcom)
6. [Fase 6: Gestione Automatica delle Versioni Future](#fase-6-gestione-automatica-delle-versioni-future)
7. [Scheda di Controllo Rapida (Cheat Sheet & Troubleshooting)](#scheda-di-controllo-rapida-cheat-sheet--troubleshooting)

---

## Fase 1: Primo Push del Progetto su GitHub

Tutto è già pronto e ripulito nel tuo computer locale (`.gitignore`, `LICENSE`, `.github/workflows/`, ecc.).

### 1. Esegui il commit iniziale in locale:
Apri il terminale nella cartella del progetto ed esegui:

```bash
cd /home/giuliano/Documenti/BHAM

# Aggiungi tutti i file puliti al tracking di Git
git add .

# Esegui il commit della release
git commit -m "feat: release v0.8.0 - BHAM industrial field-ready release"
```

### 2. Crea il repository su GitHub:
1. Accedi a GitHub con il tuo account (o organizzazione **BacsHelp**).
2. Vai su: **[https://github.com/new](https://github.com/new)**.
3. Compila i campi:
   - **Repository name:** `BHAM`
   - **Description:** `Industrial Telemetry & Network Discovery Daemon for Building Automation (Modbus, BACnet, KNX, ARP)`
   - **Visibility:** **Public** *(necessario per WinGet e per l'accesso pubblico dei tecnici)*.
   - **Initialize repository with:** **NON selezionare nulla** (né README, né .gitignore, né licenza).
4. Clicca su **Create repository**.

### 3. Collega e invia il codice:
Nel terminale della cartella esegui:

```bash
# Collega il repository remoto (usa l'URL del tuo repo)
git remote add origin https://github.com/Molonverona/BHAM.git

# Invia il codice sul branch principale
git push -u origin main
```

---

## Fase 2: Configurazione GitHub (Permessi & Token WinGet Automatico)

Per consentire a GitHub Actions di creare le release e aggiornare i tag:

### 1. Abilita i permessi di scrittura di GitHub Actions:
Nel tuo repository su GitHub:
1. Vai su **Settings ➔ Actions ➔ General**.
2. Scorri fino alla sezione **Workflow permissions**.
3. Seleziona: **Read and write permissions**.
4. Clicca **Save**.

### 2. Configura il token per l'aggiornamento automatico di WinGet (Una Tantum):
Il workflow attuale **non usa** questo token. Serve solo se in futuro si aggiunge l'invio automatico:
1. Clicca sulla tua foto profilo in alto a destra su GitHub ➔ **Settings**.
2. Nella colonna sinistra in fondo, clicca su **Developer settings** ➔ **Personal access tokens** ➔ **Tokens (classic)**.
3. Clicca su **Generate new token (classic)**:
   - **Note:** `WinGet Releaser`
   - **Expiration:** Consigliato *No expiration* (o 1 anno)
   - **Select scopes:** Spunta **`public_repo`**
4. Clicca su **Generate token** e copia il codice alfanumerico generato (`ghp_...`).
5. Torna nel repository `BHAM` ➔ **Settings ➔ Secrets and variables ➔ Actions**.
6. Clicca sul pulsante verde **New repository secret**:
   - **Name:** `WINGET_TOKEN`
   - **Secret:** *incolla il token copiato*
7. Clicca **Add secret**.

---

## Fase 3: Rilascio Ufficiale di una Versione

Per avviare la compilazione automatica e pubblicare la release ufficiale:

### Opzione A: Direttamente da Browser (Consigliata) 🌟
1. Sul tuo repository GitHub, clicca sulla scheda in alto **Actions**.
2. Nella barra sinistra clicca su **`Release – Standalone Binaries`**.
3. Clicca a destra sul pulsante **Run workflow**:
   - Seleziona `custom` nel menu a tendina.
   - Nel campo testo scrivi il numero, per esempio `1.6.1` (oppure `1.6.1-rc1` se intendi pubblicare prima una pre-release).
4. Clicca il pulsante verde **Run workflow**.

### Opzione B: Da Terminale Locale
```bash
git tag -a vX.Y.Z -m "Release vX.Y.Z"
git push origin vX.Y.Z
```

### Cosa accade ora in automatico (in circa 2-3 minuti):
- GitHub Actions crea macchine cloud Windows e Ubuntu.
- Compila gli eseguibili standalone (nessun bisogno di Python per l'utente finale).
- Crea la **Release vX.Y.Z** pubblica con allegati:
  - `bham-windows-x64-portable.zip` (archivio portatile `bham.exe` con `portable.flag`) + `.sha256`
  - `bham-windows-x64-installer-vX.Y.Z.exe` (installer Inno Setup con firma SignPath) + `.sha256`
  - `bham-linux-x64.tar.gz` (binario Linux x86_64) + `.sha256`
  - `bham_X.Y.Z_amd64.deb` (pacchetto Debian/Ubuntu con servizio di sistema) + `.sha256`
  - `scripts/install.sh` (installer one-line per Linux)
- Sottomette a SignPath la richiesta di firma digitale autenticata per i binari Windows.

---

## Fase 4: Come i Tecnici Installeranno il Software

Una volta pubblicata la release, ecco come i tecnici installeranno e useranno BHAM:

### Su Windows:
Scaricare da [Releases](https://github.com/Molonverona/BHAM/releases/latest) `bham-windows-x64-installer-vX.Y.Z.exe`, oppure l'archivio portable. Dopo l'installazione `bham --setup` aggiunge Npcap, driver e regola del firewall.

### Su Linux (x86_64):
```bash
curl -fsSL https://raw.githubusercontent.com/Molonverona/BHAM/main/scripts/install.sh | sudo bash
```

### Su Debian / Ubuntu / Linux Mint (Pacchetto Nativo .deb):
```bash
sudo apt install ./bham_X.Y.Z_amd64.deb
```

---

## Fase 5: Sfruttare al Massimo www.bacshelp.com

Il dominio `www.bacshelp.com` può diventare il centro unico di controllo per l'identità del software.

### 1. Script di Installazione sul Web Server
Carica il file [`scripts/install.sh`](scripts/install.sh) sul tuo server web nel percorso:
`https://www.bacshelp.com/bham/install.sh`

### 2. Redirect Stabili (Consigliati su Nginx / Apache / Cloudflare)
Imposta questi redirect permanenti (302) per offrire link eleganti che non cambiano mai tra una versione e l'altra:

| Link sul tuo dominio | Reindirizza automaticamente a: |
|---|---|
| `https://www.bacshelp.com/bham/download/windows` | `https://github.com/Molonverona/BHAM/releases/latest/download/bham-windows-x64-portable.zip` |
| `https://www.bacshelp.com/bham/download/deb` | `https://github.com/Molonverona/BHAM/releases/latest/download/bham_X.Y.Z_amd64.deb` |
| `https://www.bacshelp.com/bham/download/linux` | `https://github.com/Molonverona/BHAM/releases/latest/download/bham-linux-x64.tar.gz` |

### 3. Portale Documentazione su Sottodominio (`bham.bacshelp.com`)
1. Nel pannello DNS del registrar di `bacshelp.com`, aggiungi un record **CNAME**:
   - **Host:** `bham`
   - **Destinazione:** `Molonverona.github.io`
2. Nelle impostazioni del repository GitHub ➔ **Settings ➔ Pages**:
   - Seleziona branch `main` (radice `/`)
   - Nel campo **Custom domain** inserisci `bham.bacshelp.com`
Il manuale tecnico completo sarà online all'indirizzo istituzionale **`https://bham.bacshelp.com`**.

---

## Fase 6: Gestione Automatica delle Versioni Future

Quando in futuro apporterai modifiche o aggiungerai nuove feature, il rilascio di un aggiornamento richiederà **solo 1 click**:

### Metodo Web (1-Click dal Browser) 🌟
1. Vai su GitHub ➔ scheda **Actions** ➔ **Release – Standalone Binaries**.
2. Clicca su **Run workflow**.
3. Seleziona l'incremento:
   - `patch`: per correzioni minori (es. `0.8.0` ➔ `0.8.1`)
   - `minor`: per nuove feature o nuovi protocolli (es. `0.8.0` ➔ `0.9.0`)
   - `major`: per release architetturali (es. `0.8.0` ➔ `1.0.0`)
4. Clicca sul pulsante verde.

**Fine del tuo lavoro.**  
GitHub Actions aggiornerà tutti i file di versione, creerà il tag, compilerà i binari Windows e Linux, pubblicherà la nuova release.

### Metodo da Terminale Locale (Alternativo)
Se preferisci farlo dal tuo terminale:
```bash
# Esegui lo script di rilascio passando patch, minor o major:
./scripts/release.sh patch

# Invia le modifiche al cloud:
git push origin main --tags
```

---

## Scheda di Controllo Rapida (Cheat Sheet & Troubleshooting)

### File di Infrastruttura Presenti nel Repository
- [`.github/workflows/ci.yml`](.github/workflows/ci.yml): Esegue test automatici su Linux e Windows.
- [`.github/workflows/release.yml`](.github/workflows/release.yml): Pipeline cloud con build PyInstaller, pacchetti `.deb` e manifest WinGet da inviare a mano.
- [`scripts/bump_version.py`](scripts/bump_version.py): Motore di sincronizzazione versioni SemVer.
- [`scripts/release.sh`](scripts/release.sh): Script per rilascio con 1 comando dal terminale.
- [`scripts/package_deb.sh`](scripts/package_deb.sh): Compilatore pacchetti Debian nativi con permessi dialout.
- [`scripts/install.sh`](scripts/install.sh): Script one-liner di installazione per tecnici.
- [`winget/`](winget): Template manifesti ufficiali Microsoft WinGet.

### Troubleshooting Comune

| Problema | Causa | Soluzione |
|---|---|---|
| L'Action fallisce con `permission denied to github-actions[bot]` | Mancano permessi di scrittura ad Actions | Vai su Repo ➔ *Settings ➔ Actions ➔ General ➔ Workflow permissions* e seleziona **Read and write permissions**. |
| L'Action completa ma WinGet non si aggiorna | L'invio a Microsoft non è automatico | Proporre a mano il manifest allegato alla release su `microsoft/winget-pkgs`. |
| Su Linux la porta seriale `/dev/ttyUSB0` dà errore di permessi | Utente non nel gruppo `dialout` | Lo script `install.sh` o il pacchetto `.deb` aggiungono automaticamente l'utente a `dialout`. In caso manuale: `sudo usermod -aG dialout $USER` e riavvia la sessione. |
