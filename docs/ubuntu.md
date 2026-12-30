# Operar o Winlix no Ubuntu

O Winlix cria e administra VMs Windows com QEMU para cada usuário. Este guia usa Ubuntu 24.04 x86-64. O backend Debian funciona sozinho. O frontend Flatpak chama o backend instalado no host.

## Instalação e requisitos

Baixe o Debian em [Winlix Releases](https://github.com/ShiftLeftPhietro/Winlix/releases). Na pasta do download, execute:

```sh
sudo apt install ./winlix_0.5.8_amd64.deb
winlix --version
winlix --help
```

Reserve RAM e espaço livre para o Windows e para as cópias de importação e exportação. O disco cresce à medida que o convidado grava dados. O perfil define sua capacidade virtual mínima. A configuração padrão atribui 4 vCPUs, 4096 MiB e 64 GiB. Execute as VMs como o usuário da sessão gráfica. A aceleração automática usa KVM quando o usuário tem acesso a /dev/kvm e TCG nos demais casos.

## Configuração

Use `winlix config bancada` para consultar fontes, parâmetros e perfil efetivos. O Winlix lê os padrões do pacote e depois a configuração do sistema em /etc/winlix. Em seguida, lê a do usuário em ~/.config/winlix (ou no XDG_CONFIG_HOME). Em cada diretório, a ordem é winlix.toml, conf.d/*.toml em ordem alfabética e vms/NOME.toml. Opções da linha de comando substituem esses valores na execução.

Para manter a VM sem rede durante a primeira configuração do Windows, execute `winlix config bancada --no-network`. Depois de criar a conta local, desligue a VM e execute `winlix config bancada --network`. O ajuste fica salvo na configuração dessa VM.

Para usar o virt-viewer, execute `winlix start bancada --display spice`. `winlix config bancada --display spice` mantém essa escolha nos próximos boots. O pacote Debian inclui a dependência `virt-viewer`; uma instalação pelo código exige `sudo apt install virt-viewer`. O redimensionamento automático da área de trabalho requer drivers e o agente SPICE dentro do Windows. O ganho principal de velocidade do sistema vem do KVM, indicado por `winlix doctor bancada`.

Para abrir em tela cheia, use `winlix config bancada --display spice --fullscreen` e `winlix restart bancada`. O adaptador padrão `video = "std"` mantém o vídeo VGA básico. Baixe as SPICE Guest Tools em <https://www.spice-space.org/download.html>, copie o instalador para o diretório exibido por `winlix share bancada` e reinicie a VM. Instale as ferramentas como administrador no Windows a partir do CD **Winlix** e reinicie o convidado. Depois, teste `winlix restart bancada --display spice --video qxl --fullscreen` para permitir o ajuste da resolução pelo agente SPICE. Caso o Windows não exiba imagem ou não conclua o boot com QXL, volte a `--video std`. O VGA básico pode manter bordas laterais.

Para configurar uma bancada, crie ~/.config/winlix/vms/bancada.toml com:

```toml
cpus = 4
ram_mib = 6144
disk_gib = 80
acceleration = "auto"
network = true
usb_devices = ["2890:0201"]
```

## Instalar pelo catálogo ou por ISO

```sh
winlix iso search
winlix iso download en-us
winlix share bancada
winlix install bancada ~/Downloads/windows.iso --cpus 4 --ram-mib 6144 --disk-gib 80
```

Copie o instalador do MSP para o diretório indicado por share antes de instalar. O primeiro login dá acesso aos arquivos compartilhados. Use --manual para conduzir o Windows Setup. Para mídia em português, acrescente --locale pt-br.

## Usar um perfil de imagem

O esquema está no diretório protocol do repositório e em /usr/share/winlix/protocol na instalação Debian. Exemplo de perfil para uma imagem QCOW2:

```json
{"protocol":"winlix-image/v1","name":"bancada","format":"qcow2",
 "requirements":{"architecture":"x86_64","cpus":4,"ram_mib":6144,"disk_gib":64,
                 "usb_devices":["2890:0201"]}}
```

```sh
winlix import pronta ~/Downloads/pronto-windows.qcow2 --image-profile ~/Downloads/perfil.json
winlix config pronta
winlix start pronta
```

A importação copia o QCOW2 e guarda os requisitos com a VM. Coloque boot.bmp ao lado do arquivo de origem para incluí-lo na importação com perfil. Para instalar por ISO, declare o formato iso e passe --image-profile a install. O Winlix eleva padrões menores até os mínimos, reúne os IDs USB e recusa parâmetros explícitos abaixo do mínimo. Confira a capacidade virtual do disco de origem com qemu-img info.

## Iniciar, desligar e transferir

```sh
winlix list
winlix ps
winlix alias oficina bancada
winlix start oficina --no-network
winlix stop oficina
winlix restart oficina
winlix export bancada ~/Downloads/bancada-backup.iso
```

A exportação precisa de uma VM desligada e de um destino novo. A ISO inicializável inclui o disco, o perfil, o bitmap e os arquivos compartilhados. Inicie outro computador pela ISO e siga o assistente de recuperação para escolher a partição Linux e a pasta pessoal de destino. `winlix list` inclui VMs desligadas; `winlix ps` mostra as ativas. Se quiser somente uma cópia do disco, use a extensão `.qcow2`. `start --disk-gib` pode aumentar a capacidade virtual de forma persistente. Depois, amplie a partição pelo Windows.

Use `winlix stop NOME` com o nome exato de `winlix list`. Sem nome, `stop` escolhe a única VM ativa. Se o nome não existir, o Winlix sugere o mais próximo.

Para acessar o Windows pelo SSH, execute `winlix ssh NOME --prepare` e, no CD **Winlix** do convidado, execute `Winlix-Enable-SSH.cmd` como administrador. A instalação do recurso OpenSSH Server precisa de rede no Windows. Depois use `winlix ssh NOME --user USUARIO`, `winlix exec NOME --user USUARIO --command 'Get-Date'` ou `winlix exec NOME --user USUARIO --script ./tarefa.ps1`. A porta SSH encaminhada fica disponível somente em `127.0.0.1` no host; `winlix config NOME --ssh-port 2222` permite escolhê-la.

Para uma sessão gráfica que acompanhe a janela, instale `freerdp-x11` e `zenity`, execute `winlix rdp NOME --prepare` e, no CD **Winlix** do convidado, execute `Winlix-Enable-RDP.cmd` como administrador. Salve `winlix config NOME --display rdp --fullscreen --windows-user USUARIO`. O próximo `winlix start NOME` iniciará a VM e abrirá a sessão RDP quando o Windows estiver pronto; uma janela pedirá a senha. `winlix rdp NOME --scale 200` permite reconectar com escala manual e `--windowed` abre em janela. O encaminhamento RDP é restrito a `127.0.0.1` no host, e o firewall da VM aceita a porta 3389 somente do gateway QEMU.

## Remover e atualizar

```sh
winlix remove bancada
winlix remove bancada --dry-run
winlix cleanup --scan
winlix doctor bancada
winlix update --check
winlix update
```

A remoção padrão apaga o disco, todos os arquivos da VM, sua configuração de usuário, os apelidos e os resíduos de remoções anteriores. Para preservar somente o disco, escolha `--keep-volume`; o caminho será exibido. `--delete-volume` continua disponível para excluir explicitamente, inclusive um volume antes preservado. O atualizador consulta a branch packages e verifica o SHA-256 e os metadados do Debian antes de chamar o APT.

## Diagnóstico

- **KVM indisponível.** Confira as permissões de /dev/kvm ou use --acceleration tcg. O primeiro boot em TCG pode demorar.
- **Perfil recusado.** Confira o campo format, os valores inteiros positivos e os IDs USB hexadecimais no formato VID:PID. Um disco importado precisa ter a capacidade virtual exigida.
- **QEMU encerrou ao iniciar.** Leia ~/.local/share/winlix/vms/NOME/qemu.log (ou o caminho equivalente em XDG_DATA_HOME). Verifique o backend gráfico e os recursos configurados.
- **USB ausente no convidado.** Execute `winlix doctor NOME`. Se o dispositivo `2890:0201` não estiver conectado, confirme com `lsusb -d 2890:0201`. Se aparecer em `/dev/bus/usb/...` sem acesso, reconecte-o após instalar o pacote para reaplicar a regra udev `uaccess`. Confira também o driver dentro do Windows.
- **VM ainda ativa.** Aguarde o desligamento do Windows e confira `winlix ps`. `stop --force` encerra o processo e pode perder gravações pendentes.
