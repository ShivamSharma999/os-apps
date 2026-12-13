# WebOS Apps

The public app repository for [WebOS](https://github.com/ShivamSharma999/os). The **App Store** in WebOS reads
[`catalog.json`](catalog.json) from this repo, so an app added here shows up in everyone's store.

## Publish an app

1. Build your app as a `.app` package (the **App Builder** in WebOS has *Export*; or zip a folder that has a `manifest.json`).
2. Name the file after your app's id: `apps/<id>.app` (id `my-timer` → `apps/my-timer.app`).
3. Open a pull request that adds the file. A check runs on it and tells you what to fix.
4. When it is merged, `catalog.json` is rebuilt automatically and the app appears in the store (GitHub can take a few minutes to refresh its cache).

To **update** your app, replace the same file with a package that has a higher `version`. To remove it, delete the file.

### `manifest.json`

```json
{
  "id": "my-timer",
  "name": "My Timer",
  "version": "1.0.0",
  "description": "A timer (200 characters at most)",
  "author": "Your name",
  "category": "Utilities",
  "icon": "icon.svg",
  "entry": "index.html",
  "permissions": ["fs.write:/home/user/Documents"]
}
```

| Field | Rule |
| --- | --- |
| `id` | 2-32 characters: lowercase letters, digits and `-`. Not one of the reserved names (`system`, `settings`, `files`, `store`, `browser`, …). Must match the file name. |
| `name`, `version` | `version` looks like `1.0.0`. |
| `category` | `Utilities`, `Productivity`, `Creativity`, `Games`, `Developer` or `Other`. |
| `icon` | A built-in icon name, or an `.svg`/`.png`/`.jpg`/`.webp`/`.gif` file in the package. |
| `permissions` | `network`, `apps.list`, `apps.launch`, `notifications`, `fs.read:<folder>`, `fs.write:<folder>` (folders under `/home/user` or `/tmp` only). People see these and choose what to allow before installing. |

Limits: 25 MB per `.app`, 500 files, 50 MB unpacked (20 MB per file). Paths in the package must be relative, without `..`.

### Check it yourself

```sh
python3 scripts/build_catalog.py --check
```

This is the same check the pull request runs. It needs only Python 3.

## Rules

Apps run sandboxed and can do only what people allow, but the maintainer still reviews every pull request, and may refuse or remove an app that is
misleading, asks for permissions it doesn't need, or is harmful. Don't include anything you don't have the right to share.

## How it works

`scripts/build_catalog.py` reads each `apps/*.app`, validates it, and writes `catalog.json` (name, version, description, category, permissions, icon,
size, SHA-256 and the download path). The workflow in `.github/workflows/catalog.yml` runs it on every pull request (check only) and on every push to `main`
(rebuild and commit `catalog.json`). WebOS downloads the `.app` itself only when someone presses Install, and checks that its id is the one listed.

The apps that come built into WebOS (Calculator, To-do, Stopwatch & Timer, Sketchpad, Markdown Notes) are here too, as examples.
