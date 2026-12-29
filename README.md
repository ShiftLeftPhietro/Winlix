# Winlix

O Winlix executa máquinas virtuais Windows no Linux com QEMU e é voltado à operação do Teknic ClearPath MSP via USB. Cada usuário pode manter várias VMs. O instalador do MSP e a ISO do Windows são fornecidos pelo operador.

## Instalação no Ubuntu 24.04 (x86-64)

[Baixar pacote Debian](https://github.com/ShiftLeftPhietro/Winlix/raw/refs/heads/packages/winlix_0.1.0_amd64.deb) · [Baixar frontend Flatpak](https://github.com/ShiftLeftPhietro/Winlix/raw/refs/heads/packages/winlix.flatpak)

Baixe o pacote Debian e instale com o APT para resolver as dependências.

```sh
sudo apt install ./winlix_0.1.0_amd64.deb
winlix --help
```

Se estiver instalando a partir do código, use os comandos abaixo. O executável vai para `/usr/local/bin/winlix`. O pacote Debian usa `/usr/bin/winlix`. Os dois métodos usam `/etc/winlix/winlix.toml`.

```sh
sudo apt install python3 qemu-system-x86 qemu-system-gui qemu-utils genisoimage
sudo ./packaging/install.sh
```

Execute o Winlix como usuário comum em uma sessão gráfica. KVM é usado quando o processo tem acesso a `/dev/kvm`. TCG é a alternativa sem aceleração de hardware. Use a regra USB instalada pelo pacote e reconecte o ClearPath após a instalação para que o Linux aplique a permissão na sessão local ativa.

## Criar e operar uma VM

Use uma ISO x86-64 da avaliação do Windows 11 Enterprise LTSC 2024 e uma licença apropriada para o seu uso. A instalação automatizada foi adaptada do kit de origem e usa BIOS legado com ajustes no Windows Setup para a configuração virtual sem TPM. O arquivo de resposta é criado em mídia temporária acessível à VM durante a instalação. O acesso inicial padrão ao Windows é manual.

```sh
winlix share
# Copie o MSP_Installer*.exe obtido com a Teknic para a pasta exibida.
winlix install --iso ~/Downloads/windows11-ltsc.iso
winlix list
winlix stop
winlix start
```

O script do primeiro login copia os arquivos do CD para o desktop e abre o instalador do MSP se ele estiver presente. Confirme a instalação do driver USB no Windows. Após conectar o motor, o QEMU encaminha o identificador USB `2890:0201` à VM. Use apenas uma VM por vez com o motor físico. Se preferir usar o assistente do Windows, passe `install --manual` e execute o MSP pelo CD compartilhado.

O desligamento padrão envia um pedido ACPI. Se o sistema convidado estiver travado, `winlix stop --force` encerra o QEMU imediatamente e pode perder alterações pendentes. `winlix list` mostra as VMs ativas do usuário, incluindo PID e estado. Para outra VM, use `winlix --vm bancada start`, com o mesmo seletor nos comandos de instalação e desligamento.

Os discos, logs e arquivos de cada VM ficam em `${XDG_DATA_HOME:-~/.local/share}/winlix/vms/<nome>/`. Para reaproveitar um disco do kit antigo, desligue a VM original e copie `build/windows.qcow2` para `windows.qcow2` na pasta da VM no Winlix. `winlix share` materializa a pasta correspondente. Configurações e dados do Windows já gravados no disco acompanham a cópia.

Para trocar arquivos nos dois sentidos, execute `winlix exchange` e abra no Windows o endereço exibido com o token da sessão. O servidor escuta no loopback do Linux e a VM o alcança pela rede de usuário do QEMU. Os arquivos ficam em `exchange/`, com limite de 256 MiB por envio. Pressione Ctrl+C para encerrar a sessão.

## Configuração do sistema

Edite `/etc/winlix/winlix.toml` para definir RAM, vCPUs, tamanho inicial do disco virtual, exibição, rede, aceleração, dispositivos USB e ISO padrão. Para sobrescrever chaves por VM, crie `/etc/winlix/vms/<nome>.toml`. Por exemplo, para a VM `bancada`:

```toml
ram_mib = 8192
cpus = 4
disk_gib = 96
windows_user = "operador"
password_file = "/etc/winlix/bancada.password"
auto_logon = false
```

Sem `password_file`, o instalador pede a senha duas vezes no terminal. Se usar o arquivo, coloque nele somente a senha e restrinja a leitura ao proprietário e, se necessário, ao grupo autorizado. O usuário que chama o Winlix precisa poder lê-lo. `windows_user`, `password_file` e `auto_logon` se aplicam à instalação do Windows. O login automático, quando ativado, é feito uma vez. O novo tamanho do disco se aplica à criação de uma VM. RAM, vCPUs, exibição e dispositivos USB são lidos ao iniciar o QEMU.

## Flatpak

O Flatpak é um frontend de terminal para a instalação nativa. Ele executa o Winlix no host via `flatpak-spawn --host`, com acesso à configuração do sistema e aos dispositivos gerenciados pelo QEMU nativo. Instale o pacote Debian ou o Winlix a partir do código antes de usar o frontend. Use o comando nativo para a instalação interativa do Windows e para a transferência de arquivos.

```sh
flatpak install --user ./winlix.flatpak
flatpak run io.github.ShiftLeftPhietro.winlix list
flatpak run io.github.ShiftLeftPhietro.winlix start
flatpak run io.github.ShiftLeftPhietro.winlix stop
```

Para gerar os arquivos de distribuição, use `./packaging/build-deb.sh` e `./packaging/build-flatpak.sh`. O Flatpak usa o runtime Freedesktop 25.08 em x86-64. Os pacotes são gerados em `dist/`. O manifesto em `packaging/` também pode ser usado com `flatpak-builder`.

O workflow de release publica os dois arquivos no GitHub Releases quando uma tag de versão é enviada.

[Documentação do formato Flatpak](https://docs.flatpak.org/en/latest/single-file-bundles.html)
