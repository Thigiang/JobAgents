#!/bin/sh
# render latex [pdflatex|xelatex]   compiles /work/in.tex  -> /work/in.pdf
# render docx                       converts /work/in.docx -> /work/in.pdf
set -u
export HOME=/tmp
case "$1" in
  latex)
    engine="${2:-pdflatex}"
    case "$engine" in pdflatex|xelatex) ;; *) echo "unknown engine" >&2; exit 2 ;; esac
    # openin_any/openout_any=p: LaTeX may only read and write files in this folder (no /etc/passwd, no dotfiles).
    # -no-shell-escape: LaTeX may not run programs.
    openin_any=p openout_any=p timeout 40 "$engine" -no-shell-escape -interaction=nonstopmode -halt-on-error in.tex >/dev/null 2>&1
    status=$?
    [ -f in.log ] && grep -m 5 '^!' in.log >&2
    exit $status ;;
  docx)
    timeout 60 soffice --headless --norestore --nolockcheck --convert-to pdf --outdir /work /work/in.docx >/dev/null 2>&1
    exit $? ;;
  *) echo "usage: render latex [engine] | render docx" >&2; exit 2 ;;
esac
