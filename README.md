# ISOs para o Winlix no Linux

Esta branch reúne os links das mídias oficiais que o Winlix aceita. Os links baixam a ISO diretamente da Microsoft.

| Edição | Arquitetura | Idioma | Download |
| --- | --- | --- | --- |
| Windows 11 Enterprise LTSC 2024 Evaluation | x64 | Inglês (EUA), padrão | [ISO en-US](https://go.microsoft.com/fwlink/?linkid=2289029) |
| Windows 11 Enterprise LTSC 2024 Evaluation | x64 | Português (Brasil) | [ISO pt-BR](https://go.microsoft.com/fwlink/?linkid=2289301) |

Consulte o catálogo oficial com `winlix iso search`. Para instalar usando um arquivo baixado, informe o caminho:

```sh
winlix install --iso ~/Downloads/arquivo-en-us.iso
winlix install --locale pt-br --iso ~/Downloads/arquivo-pt-br.iso
```

Para usar a ISO em uma VM Scania R560, forneça separadamente o instalador do ClearPath MSP. Os arquivos desta branch são referências para a mídia de instalação.

[Microsoft Evaluation Center](https://www.microsoft.com/en-us/evalcenter/download-windows-11-enterprise) · [Downloads da Teknic](https://teknic.com/downloads/)

## Imagem personalizada

[pronto-windows](pronto-windows/README.md)
