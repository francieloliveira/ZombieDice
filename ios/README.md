# Zombie Dice para iOS (SwiftUI)

App nativo para jogar no mesmo iPhone, passando o aparelho entre 2 e 8 jogadores.
A lógica em `ZombieDice/Jogo.swift` é uma porta de `jogo.py` e segue as mesmas regras do README.
A partida é salva a cada ação, então dá para fechar o app e continuar depois.

Este app é uma versão local, à parte da entrega web multijogador descrita em `docs/produto/caminho.md`.

## Compilar e instalar

```sh
cd ios
xcodegen generate            # recria ZombieDice.xcodeproj a partir de project.yml
xcodebuild test -scheme ZombieDice -destination 'platform=iOS Simulator,name=<simulador>'
xcodebuild build -scheme ZombieDice -destination 'id=<UDID do iPhone>' -derivedDataPath build -allowProvisioningUpdates
xcrun devicectl device install app --device <UDID do iPhone> build/Build/Products/Debug-iphoneos/ZombieDice.app
```
