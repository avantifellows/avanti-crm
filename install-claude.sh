#!/bin/bash
set -e

echo ""
echo "============================================"
echo "  Claude Code — cold install"
echo "============================================"
echo ""

# 1. Homebrew
if ! command -v brew &>/dev/null; then
  echo "→ Installing Homebrew..."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

  # Add brew to PATH for Apple Silicon and Intel
  if [[ -f /opt/homebrew/bin/brew ]]; then
    echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [[ -f /usr/local/bin/brew ]]; then
    echo 'eval "$(/usr/local/bin/brew shellenv)"' >> "$HOME/.zprofile"
    eval "$(/usr/local/bin/brew shellenv)"
  fi
  echo "✓ Homebrew installed"
else
  echo "✓ Homebrew already installed"
fi

# 2. Git
if ! command -v git &>/dev/null; then
  echo "→ Installing git..."
  brew install git
  echo "✓ git installed"
else
  echo "✓ git already installed"
fi

# 3. Node.js (via nvm for clean version management)
if ! command -v node &>/dev/null; then
  echo "→ Installing Node.js..."
  brew install node
  echo "✓ Node.js installed"
else
  echo "✓ Node.js already installed ($(node --version))"
fi

# 4. Claude Code
if ! command -v claude &>/dev/null; then
  echo "→ Installing Claude Code..."
  npm install -g @anthropic-ai/claude-code
  echo "✓ Claude Code installed"
else
  echo "✓ Claude Code already installed ($(claude --version 2>/dev/null || echo 'version unknown'))"
fi

echo ""
echo "============================================"
echo "  All done!"
echo ""
echo "  Run:  claude"
echo "  Then follow the login prompt to connect"
echo "  your Anthropic / Claude account."
echo "============================================"
echo ""
