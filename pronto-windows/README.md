# pronto-windows

Catálogo de distribuição separado: [Pronto-ISOs, branch `isos`](https://github.com/ShiftLeftPhietro/Pronto-ISOs/tree/isos).

Imagem de VM Pronto para o Winlix no Linux. O formato do disco exportado é QCOW2. O perfil usa Windows 11 Enterprise LTSC 2024 Evaluation x64, ClearPath MSP 2.0.144 e a identidade visual da Pronto.

## Usar uma imagem exportada

Depois de obter o arquivo em um canal de distribuição autorizado, use o Winlix principal:

```sh
winlix --vm pronto-windows import ~/Downloads/pronto-windows.qcow2
winlix start pronto-windows
```

O arquivo opcional `boot.bmp` vai ao lado de `windows.qcow2` no perfil para exibir a marca durante o boot do QEMU. A tela de entrada do Windows é configurada dentro do disco.

Esta página identifica o perfil e as fontes oficiais para a preparação local. A disponibilidade pública do disco depende da autorização de redistribuição da mídia Windows e do instalador da Teknic.

[Microsoft Evaluation Center](https://www.microsoft.com/en-us/evalcenter/download-windows-11-enterprise) · [Downloads da Teknic](https://teknic.com/downloads/) · [Pronto](https://pronto.ai/)
