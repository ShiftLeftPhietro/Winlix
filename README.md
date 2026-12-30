# Winlix

O Winlix executa máquinas virtuais Windows no Linux com QEMU e é voltado à operação do Teknic ClearPath MSP via USB. Cada usuário pode manter várias VMs. O instalador do MSP e a ISO do Windows são fornecidos pelo operador.

## Instalação no Ubuntu 24.04 (x86-64)

[Baixar pacote Debian](https://github.com/ShiftLeftPhietro/Winlix/releases) · [Baixar frontend Flatpak](https://github.com/ShiftLeftPhietro/Winlix/releases)

Baixe o pacote Debian e instale com o APT para resolver as dependências.

```sh
sudo apt install ./winlix_0.5.9_amd64.deb
winlix --version
winlix --help
```

Se estiver instalando a partir do código, use os comandos abaixo. O executável vai para `/usr/local/bin/winlix`. O pacote Debian usa `/usr/bin/winlix`. Os dois métodos usam `/etc/winlix/winlix.toml`.

```sh
sudo apt install python3 qemu-system-x86 qemu-system-gui qemu-utils virt-viewer genisoimage curl grub-common grub-pc-bin grub-efi-amd64-bin xorriso mtools busybox-static cpio kmod zstd
sudo ./packaging/install.sh
```

Execute o Winlix como usuário comum em uma sessão gráfica. KVM é usado quando o processo tem acesso a `/dev/kvm`. TCG é a alternativa sem aceleração de hardware. Use a regra USB instalada pelo pacote e reconecte o ClearPath após a instalação para que o Linux aplique a permissão na sessão local ativa.

## Criar e operar uma VM

O catálogo integrado consulta a Microsoft e mostra as ISOs do Windows 11 Enterprise LTSC 2024 Evaluation x64 aceitas pelo Winlix. O download padrão usa inglês dos EUA. O catálogo também pode oferecer português do Brasil. A instalação automatizada foi adaptada do kit de origem e usa BIOS legado com ajustes no Windows Setup para a configuração virtual sem TPM. O arquivo de resposta é criado em mídia temporária acessível à VM durante a instalação. O acesso inicial padrão ao Windows é manual.

```sh
winlix share
# Copie o MSP_Installer*.exe obtido com a Teknic para a pasta exibida.
winlix iso search
winlix install
winlix list
winlix ps
winlix stop
winlix start
```

As ISOs baixadas ficam em `${XDG_DATA_HOME:-~/.local/share}/winlix/iso/`. Use `winlix install --locale pt-br` para baixar e instalar em português. `winlix iso download pt-br --refresh` consulta e baixa novamente a mídia oficial. Para usar um arquivo que você já baixou, execute `winlix install ~/Downloads/windows11-ltsc.iso` para a VM padrão ou `winlix install bancada ~/Downloads/windows11-ltsc.iso` para outra VM. `install --iso CAMINHO` continua disponível. Ao usar uma ISO em português, passe também `--locale pt-br`. Uma ISO local definida em `iso` no arquivo de configuração tem precedência sobre o download automático.

O script do primeiro login copia os arquivos do CD para o desktop e abre o instalador do MSP se ele estiver presente. Confirme a instalação do driver USB no Windows. Após conectar o motor, o QEMU encaminha o identificador USB `2890:0201` à VM. Use apenas uma VM por vez com o motor físico. Se preferir usar o assistente do Windows, passe `install --manual` e execute o MSP pelo CD compartilhado.

O desligamento padrão envia um pedido ACPI. Se o sistema convidado estiver travado, `winlix stop --force` encerra o QEMU imediatamente e pode perder alterações pendentes. `winlix list` mostra todas as VMs criadas, inclusive as desligadas; `winlix ps` mostra apenas as que estão em funcionamento, com PID e estado. Para outra VM, use `winlix start bancada`. Você também pode dar apelidos a discos de VMs já criadas sem mudar o nome da pasta ou da configuração:

`winlix restart pronto-windows` solicita o desligamento do Windows, aguarda a VM parar e inicia com as configurações salvas. `--timeout 90` aumenta a espera; `--force` encerra o QEMU imediatamente antes de iniciar novamente.

`winlix stop pronto-windows` usa o nome exibido por `winlix list`. Se houver apenas uma VM ativa, `winlix stop` sem nome escolhe essa VM. Um nome digitado incorretamente produz uma sugestão em vez de dizer que a VM já está desligada.

```sh
winlix alias oficina bancada
winlix start oficina
winlix stop oficina
winlix unalias oficina
```

`winlix alias oficina` cria um apelido para a VM padrão. Os apelidos são persistentes por usuário e aparecem em `winlix list` e, quando a VM está ativa, em `winlix ps`.

Os discos, logs e arquivos de cada VM ficam em `${XDG_DATA_HOME:-~/.local/share}/winlix/vms/<nome>/`. Para reaproveitar um disco do kit antigo, desligue a VM original e copie `build/windows.qcow2` para `windows.qcow2` na pasta da VM no Winlix. `winlix share` materializa a pasta correspondente. Configurações e dados do Windows já gravados no disco acompanham a cópia.

Para trocar arquivos nos dois sentidos, execute `winlix exchange` e abra no Windows o endereço exibido com o token da sessão. O servidor escuta no loopback do Linux e a VM o alcança pela rede de usuário do QEMU. Os arquivos ficam em `exchange/`, com limite de 256 MiB por envio. Pressione Ctrl+C para encerrar a sessão.

## Tamanho da VM e ciclo de vida do disco

Passe opções ao instalar ou iniciar uma VM para sobrescrever a configuração.

```sh
winlix install bancada --ram-mib 6144 --cpus 4 --disk-gib 96
winlix start bancada --ram-mib 8192 --cpus 6 --disk-gib 128
winlix config bancada
```

RAM, vCPUs, exibição, rede e aceleração escolhidas na linha de comando valem para a execução atual. Use `--no-network` para iniciar sem rede. `--disk-gib` em `start` amplia o volume de forma persistente. O comando recusa reduzir o disco. Se o Windows continuar mostrando o tamanho antigo da partição, amplie-a pelo Gerenciamento de Disco.

`winlix config bancada --no-network` salva a rede desligada para os próximos boots; `winlix config bancada --network` a religa. `winlix doctor bancada` verifica QEMU, KVM, espaço, disco, perfil, rede e os dispositivos USB configurados.

Para abrir o Windows pelo virt-viewer com SPICE, execute `winlix start bancada --display spice` ou salve a preferência com `winlix config bancada --display spice`. O pacote Debian instala `virt-viewer`. O Winlix continua usando KVM quando disponível; SPICE melhora a visualização, mas não substitui a aceleração da CPU. Recursos como redimensionamento automático da resolução dependem dos drivers e do agente SPICE instalados no Windows.

Para abrir em tela cheia, use `winlix config pronto-windows --display spice --fullscreen` e depois `winlix restart pronto-windows`. O Winlix abre `remote-viewer`; o adaptador de vídeo padrão é VGA (`video = "std"`), que permite iniciar o Windows antes de instalar drivers adicionais. Baixe as SPICE Guest Tools do [projeto SPICE](https://www.spice-space.org/download.html), copie o instalador para a pasta de `winlix share pronto-windows` e reinicie a VM. No Windows, abra o CD **Winlix**, execute o instalador como administrador e reinicie o convidado. Para testar o driver QXL e o ajuste automático da resolução, use `winlix restart pronto-windows --display spice --video qxl --fullscreen`. Se QXL não exibir o Windows, reinicie com `--video std`; a imagem pode manter bordas laterais nesse modo. Para voltar à janela, use `winlix config pronto-windows --no-fullscreen` e reinicie.

Para usar a resolução dinâmica do Windows por RDP, instale `freerdp-x11` e `zenity` no host, execute `winlix rdp pronto-windows --prepare` e abra `Winlix-Enable-RDP.cmd` como administrador no CD **Winlix** da VM. Salve `winlix config pronto-windows --display rdp --fullscreen --windows-user admin`. A partir daí, **`winlix start pronto-windows` inicia a VM e abre a sessão RDP automaticamente**, com a senha solicitada em uma janela local quando o Windows estiver pronto. Se o Windows estiver aplicando atualizações, o visualizador aguarda até duas horas, tenta reconectar após reinicializações e mantém a VM ligada. O cliente ajusta a escala quando o GNOME usa XWayland; `winlix rdp pronto-windows --scale 200` permite reconectar e definir a escala manualmente. A porta 3389 da VM é encaminhada somente para `127.0.0.1` no host. O acesso exige a senha da conta Windows e mantém a autenticação em nível de rede ativada.

## Terminal e execução remota

O Winlix encaminha a porta 22 da VM para uma porta local acessível apenas no próprio host. Para ativar o OpenSSH Server no Windows, execute `winlix ssh pronto-windows --prepare`, inicie ou reinicie a VM e, no CD **Winlix**, execute `Winlix-Enable-SSH.cmd` como administrador. Essa etapa precisa de rede dentro do Windows para instalar o componente opcional. Use a conta e a senha locais do Windows ao conectar.

```sh
winlix ssh pronto-windows --user NOME_DO_USUARIO
winlix exec pronto-windows --user NOME_DO_USUARIO --command 'Get-ComputerInfo | Select-Object CsName'
winlix exec pronto-windows --user NOME_DO_USUARIO --script ./manutencao.ps1
```

`exec --command` executa PowerShell; `exec --script` lê um arquivo `.ps1` do host e o envia pela conexão SSH. Por padrão, a porta local é escolhida de forma estável pelo nome da VM. `winlix config pronto-windows --ssh-port 2222` escolhe uma porta própria para os próximos boots. Se não houver rede ou a VM estiver desligada, os comandos recusam a conexão.

Desligue a VM antes de removê-la. `remove` apaga a VM e seus resíduos por padrão:

```sh
winlix remove bancada
winlix remove bancada --dry-run
winlix cleanup --scan
winlix remove outra-vm --keep-volume
winlix import recuperada /caminho/do/disco-mantido/windows.qcow2
```

A remoção padrão apaga o disco, os arquivos da VM, seus apelidos, sua configuração de usuário, o socket, o lock e os arquivos de remoções anteriores da mesma VM em `removed/`. `--delete-volume` continua aceito como forma explícita do mesmo comportamento. `--keep-volume` preserva **somente** o disco em `removed/` e mostra seu caminho; todos os demais arquivos da VM são apagados. Para limpar um disco anteriormente preservado, execute `winlix remove NOME --delete-volume` novamente. Configurações globais em `/etc/winlix/` e ISOs exportadas fora da pasta da VM não são apagadas. A importação faz uma cópia, preservando o arquivo de origem.

`--dry-run` lista os caminhos que serão removidos e o espaço ocupado, sem apagar arquivos. `cleanup --scan` mostra arquivos de remoções anteriores, locks, configurações e apelidos sem VM, sem removê-los.

## Scania R560 e exportação

O perfil usa o mesmo comando `winlix`. Para montar uma VM do Scania R560, use a pasta de compartilhamento da VM `scania-r560` e coloque nela o instalador `MSP_Installer*.exe` da Teknic.

```sh
winlix share scania-r560
winlix install scania-r560
```

No primeiro login, conclua o instalador do MSP e confirme a instalação do driver da Teknic. Com a VM desligada, gere uma ISO inicializável de recuperação:

```sh
winlix stop scania-r560
winlix export scania-r560 ~/Downloads/Winlix-Scania-R560.iso
```

Inicialize outro computador pela ISO (UEFI ou BIOS). O ambiente de recuperação verifica o SHA-256 de cada parte, pede a partição Linux de destino e o caminho da pasta pessoal nessa partição, e só restaura a VM após confirmação explícita. Instale o Winlix no computador de destino e execute `winlix start scania-r560`. A restauração exige espaço suficiente para o disco QCOW2. Os arquivos compartilhados e o perfil da VM acompanham a ISO; se houver configuração específica da VM, ela também é copiada. O primeiro export em sistemas que protegem `/boot/vmlinuz-*` pode baixar o pacote oficial do kernel Ubuntu instalado, portanto precisa de rede. A mídia contém os dados e contas da VM: guarde-a com cuidado.

Para uma cópia apenas do disco, mantenha a extensão `.qcow2` e importe-a depois:

```sh
winlix export scania-r560 ~/Downloads/Winlix-Scania-R560.qcow2
winlix import scania-r560 ~/Downloads/Winlix-Scania-R560.qcow2
winlix start scania-r560
```

Para exibir a marca no início do boot, copie o arquivo `boot.bmp` para a mesma pasta de `windows.qcow2`. `winlix share scania-r560` mostra a pasta `shared` dentro do diretório da VM.

A exportação inclui o disco convidado completo. Confira as contas, os arquivos e os termos aplicáveis antes de compartilhar a imagem.

[Catálogo de ISOs do Winlix](https://github.com/ShiftLeftPhietro/Winlix/tree/isos) · [Downloads da Teknic](https://teknic.com/downloads/)

## Configuração do sistema

A configuração é lida nesta ordem, com os arquivos posteriores sobrescrevendo as mesmas chaves:

1. Padrões distribuídos com o Winlix.
2. `/etc/winlix/winlix.toml`, arquivos `/etc/winlix/conf.d/*.toml` em ordem alfabética e `/etc/winlix/vms/<nome>.toml`.
3. Os mesmos caminhos relativos em `${XDG_CONFIG_HOME:-~/.config}/winlix/`, para ajustes do operador.
4. Opções de linha de comando.

`winlix config <nome>` mostra os arquivos carregados e os valores resolvidos. Você pode definir RAM, vCPUs, tamanho inicial do disco virtual, exibição, rede, aceleração, dispositivos USB, ISO local e idioma padrão do catálogo. Por exemplo, para a VM `bancada`:

```toml
ram_mib = 8192
cpus = 4
disk_gib = 96
windows_user = "operador"
password_file = "/etc/winlix/bancada.password"
auto_logon = false
```

Sem `password_file`, o instalador pede a senha duas vezes no terminal. Se usar o arquivo, coloque nele somente a senha e restrinja a leitura ao proprietário e, se necessário, ao grupo autorizado. O usuário que chama o Winlix precisa poder lê-lo. `windows_user`, `password_file` e `auto_logon` se aplicam à instalação do Windows. O login automático, quando ativado, é feito uma vez. O novo tamanho do disco se aplica à criação de uma VM. RAM, vCPUs, exibição e dispositivos USB são lidos ao iniciar o QEMU.

## Atualizações

```sh
winlix update --check
winlix update
```

O atualizador consulta a branch `packages` do GitHub. Para instalar, ele confere o SHA-256 e os metadados do Debian e chama o APT. O APT pode pedir a senha de administração no terminal. Ao atualizar de uma versão anterior à 0.4.0, instale o novo `.deb` uma vez.

## Flatpak

O Flatpak é um frontend de terminal para a instalação nativa. Ele executa o Winlix no host via `flatpak-spawn --host`, com acesso à configuração do sistema e aos dispositivos gerenciados pelo QEMU nativo. Instale o pacote Debian ou o Winlix a partir do código antes de usar o frontend. Use o comando nativo para a instalação interativa do Windows e para a transferência de arquivos.

```sh
flatpak install --user ./winlix.flatpak
flatpak run io.github.ShiftLeftPhietro.winlix list
flatpak run io.github.ShiftLeftPhietro.winlix start oficina
flatpak run io.github.ShiftLeftPhietro.winlix stop oficina
```

Para gerar os arquivos de distribuição, use `./packaging/build-deb.sh` e `./packaging/build-flatpak.sh`. O Flatpak usa o runtime Freedesktop 25.08 em x86-64. Os pacotes são gerados em `dist/`. O manifesto em `packaging/` também pode ser usado com `flatpak-builder`.

O workflow de release publica os dois arquivos no GitHub Releases quando VERSION muda na main ou quando uma tag de versão correspondente é enviada.

[Documentação do formato Flatpak](https://docs.flatpak.org/en/latest/single-file-bundles.html)

[Guia do Ubuntu e perfis de imagem](docs/ubuntu.md)

[Guia da ISO de recuperação](docs/recovery.md)
