# Noether

> A lightweight, Python-powered programming language and toolchain designed around `.nth` source files.

Noether is built from the ground up with clarity, simplicity, and iterative engineering at its core. This repository tracks the full evolution of the project—from early prototypes (`v0.2`) to the latest release (`v1.1`).

---

## What's Inside

The repository is organized chronologically so you can explore both the latest build and how the architecture evolved:

* **`noether/`** — Core source files and primary implementation
* **`noether-v1.1/`** — Latest stable version with the newest language features and fixes
* **`noether-v1.0/`** — First major milestone release
* **`noether-v0.2/` – `noether-v0.9/`** — Iterative development snapshots and early prototypes
* **`research/`** — Design notes, language specs, experiments, and theoretical background

---

## Getting Started

### Prerequisites
* **Python 3.8+** installed on your system
* Git (to clone the repository)

### Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com
   cd noether
   ```

2. **Navigate to the latest version:**
   ```bash
   cd noether-v1.1
   ```

3. **Install dependencies (if applicable):**
   ```bash
   pip install -r requirements.txt
   ```

---

## Quick Guide: Writing & Running `.nth` Code

### 1. Create a `.nth` file
Create a file named `hello.nth` and write your code:

```text
// Example .nth syntax — replace with your actual Noether code
[Insert a short, clean .nth snippet here, e.g., variable declaration, function, or print statement]
```

### 2. Run it via the CLI
Execute your `.nth` script using the Noether CLI:

```bash
python [entry_script.py] [command/flags] hello.nth
```

### Common CLI Commands

| Command / Flag | Description |
| :--- | :--- |
| `[e.g., run <file.nth>]` | Executes a `.nth` source file |
| `[e.g., build <file.nth>]` | Compiles or packages the code |
| `[e.g., --version]` | Displays the current Noether version |
| `[e.g., --help]` | Lists all available CLI options |

---

## Language Highlights

* **Clean `.nth` Syntax:** Built to be readable and easy to reason about without unnecessary boilerplate.
* **Pure Python Engine:** Easy to inspect, modify, and extend without complex C/C++ build chains.
* **Transparent Evolution:** Every milestone from `v0.2` to `v1.1` is preserved in the repo for reference and benchmarking.

---

## Roadmap & Future Plans

* [ ] [Add upcoming feature 1, e.g., Standard library expansion]
* [ ] [Add upcoming feature 2, e.g., Better error diagnostics & stack traces]
* [ ] [Add upcoming feature 3, e.g., Package/module imports]

---

## Contributing & Research

Interested in how Noether works under the hood? Check out the [`research/`](./research) directory for notes and experiments behind the language design. Issues, ideas, and pull requests are always welcome.
