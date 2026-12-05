<p align="center">
  <img src=".github/assets/autoscrapper-demo.gif" alt="autoscrapper_logo4">
</p>



## Arc Raiders Inventory Auto Scrapper

Automates Arc Raiders inventory actions (Sell/Recycle) using screen capture and Tesseract (OCR).

**This program does not hook into the game process, but there is no guarantee it will not be flagged by anti-cheat systems or violate the game’s Terms of Service. Use at your own risk.**

## Setup

### Clone the repo
From a terminal:
- `git clone https://github.com/zappybiby/ArcRaiders-AutoScrapper.git`
- `cd ArcRaiders-AutoScrapper`

### Windows 10/11 (64-bit)
Requires [Microsoft Visual C++ Redistributable (x64)](https://aka.ms/vc14/vc_redist.x64.exe).

**From the repo root, run the setup script**

In PowerShell:

```powershell
Set-ExecutionPolicy -ExecutionPolicy Bypass -Scope Process -Force
.\scripts\setup-windows.ps1
```

### Linux
**From the repo root, run the setup script**

`bash scripts/setup-linux.sh`

## Features

- Tell AutoScrapper your current quests and it will set the rules so that current and future quest items are saved

  ![Selecting Movie Night and reviewing inferred quest progress](.github/assets/autoscrapper-quest-demo.gif)

- Edit rules in the terminal interface

  ![Scrolling through items and choosing Keep, Sell, and Recycle](.github/assets/autoscrapper-rules-demo.gif)
