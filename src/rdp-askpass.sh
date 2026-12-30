#!/bin/sh
if ! command -v zenity >/dev/null 2>&1; then
    echo 'Instale zenity para abrir a janela de senha do RDP.' >&2
    exit 1
fi
exec zenity --password --title='Winlix · Windows' --text='Digite a senha da sua conta Windows'
