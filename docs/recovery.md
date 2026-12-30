# ISO de recuperação do Winlix

Desligue a VM e exporte a mídia:

```sh
winlix stop oficina
winlix export oficina ~/Downloads/oficina.iso
```

A ISO contém um ambiente Linux mínimo, uma cópia independente do disco QCOW2, o perfil da imagem, `boot.bmp`, os arquivos das pastas compartilhadas e a configuração específica da VM, se existir. O exportador verifica a estrutura do QCOW2 convertido, divide o disco em partes menores que 2 GiB e grava hashes SHA-256. A mídia pode conter contas, senhas e dados do Windows.

Inicialize o computador de destino pela ISO, com Secure Boot desativado. Escolha a entrada normal ou a entrada serial. O programa confere os arquivos antes de pedir a partição Linux que receberá a VM. Informe uma partição gravável e o caminho da pasta pessoal dentro dela, por exemplo `home/usuario` para uma partição raiz ou `usuario` para uma partição `/home` separada. A pasta pessoal deve existir. O programa mostra o caminho final e exige a palavra `SIM` antes de copiar. Ele recusa sobrescrever uma VM existente.

Depois da restauração, inicialize o Linux do computador de destino, instale o Winlix e execute `winlix start oficina`. Os programas instalados **dentro** do Windows acompanham o disco. Os componentes do host, como QEMU, Winlix e regras USB, precisam estar instalados no computador de destino. O ambiente de recuperação tenta montar ext4, btrfs, XFS, FAT, exFAT e NTFS3 conforme os módulos presentes no kernel. Se a partição Linux estiver criptografada ou usar um sistema de arquivos não reconhecido, desbloqueie-a por outro Linux e copie manualmente o conteúdo da ISO para a pasta da VM.

O exportador exige GRUB, xorriso, mtools, BusyBox estático, cpio, kmod, qemu-img e os módulos do kernel Linux instalado. O pacote Debian instala as ferramentas necessárias. Se o kernel em `/boot` não puder ser lido pelo usuário, o exportador baixa e extrai o pacote oficial da mesma versão pelo APT; nesse caso, a primeira exportação exige rede. Reserve espaço livre para a cópia comprimida, suas partes e a ISO final.

Para copiar apenas o disco, use `winlix export oficina oficina.qcow2` e depois `winlix import outra-vm oficina.qcow2`. Essa saída não é inicializável e não inclui os arquivos auxiliares.
