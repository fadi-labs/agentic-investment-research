# Third-party notices

The `git-commit`, `git-commit-push`, `git-commit-push-pr` and `git-sync` skills are adapted from
https://github.com/generic-automation-and-it/smooth-devex-template (commit 92b8d58).

Changes: paths point to `.claude/`; skills call each other in the same session instead of as sub-agents;
`git-commit` runs the project's pre-commit steps; `git-commit-push` refuses to push `main`;
`git-sync` stops on uncommitted changes instead of committing them; PR titles use plain Conventional Commits
without a ticket; `get-pr-metadata.sh` no longer needs `jq`.

```text
MIT License

Copyright (c) 2026 generic-automation-and-it 

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```
