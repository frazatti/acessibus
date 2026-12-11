# AcessiBus Android

Aplicativo React Native com Expo. A primeira entrega é o APK Android. A versão web em produção continua em `prototipo-front/`.

## Desenvolvimento e APK

Use Node 22, JDK 17 e Android Studio com Android SDK 36, Build Tools 36, platform-tools e o NDK solicitado pelo Gradle. Configure `JAVA_HOME` e `ANDROID_HOME`. Em `frontend/`:

```sh
npm ci
npm run typecheck
npm test
npm run android -- --device
```

No Windows, use uma cópia de trabalho com caminho curto (por exemplo, `C:\src\acessibus`). O CMake e o Ninja podem exceder o limite de caminhos do Windows na compilação do código nativo. Se o build falhar com `Filename longer than 260 characters`, rode `npm ci` e gere o projeto Android novamente na cópia de caminho curto.

Para gerar o APK autônomo de distribuição interna, vincule este diretório ao projeto EAS da equipe e execute:

```sh
npm run build:apk
adb install -r caminho-do-apk.apk
```

O perfil `preview` gera APK assinado. Use a mesma chave para atualizar instalações existentes. Para um teste local sem EAS, gere o projeto com `npx expo prebuild --platform android`, entre em `android/` e rode `gradlew.bat :app:assembleRelease` no Windows. O APK em `app/build/outputs/apk/release/` usa a assinatura de teste do template Expo. Use essa assinatura apenas para testes locais. O diretório gerado, APKs e chaves ficam fora do Git. O código nativo fica no módulo Expo em `modules/acessibus-audio/`.

Defina `EXPO_PUBLIC_API_URL` e `EXPO_PUBLIC_WS_URL` para o ambiente de homologação no build. Inclua os prefixos `/api` e `/ws` usados pelo proxy. Os padrões apontam para o AcessiBus em produção. Use credenciais e rotas de teste na homologação.

Em ambientes com autenticação obrigatória, implante o backend desta migração antes do APK. O app autentica o WebSocket pelo cabeçalho `Authorization`, e o backend continua aceitando a sessão web existente.

## Aceite do APK no Android

Registre a versão do APK, do Android e do TalkBack e teste com voz em português do Brasil. Use o moto g56 conectado por USB e repita em um segundo Android antes da distribuição.

| Área | Verificação no aparelho |
| --- | --- |
| Instalação | Abra a partir do ícone com Metro desligado. Faça instalação limpa e atualização com a mesma assinatura. |
| Login | Explore por toque e deslize para localizar os dois campos. Ouça “Digite seu usuário” e “Digite sua senha” sem uma parada adicional nos rótulos visuais. Teste mostrar a senha, credencial inválida e restauração da sessão. |
| Configurações | Toque também no lado direito das linhas. Nome e Usuário só anunciam seus valores com os respectivos rótulos. Cada opção anuncia o estado e responde ao duplo toque. O fundo fica silencioso. Role com dois dedos até o GPS e volte ao topo. |
| Chat | Envie uma pergunta com resposta que contenha negrito, lista e link. Ouça um único anúncio sem os asteriscos de formatação. Releia a mensagem no histórico e teste nova tentativa após falha de conexão. |
| Voz | Inicie e pause o microfone com duplo toque. Escute a resposta completa, navegue durante a reprodução e teste uma nova fala, permissão negada e perda de rede. |
| Viagem | Use uma rota de homologação e uma sequência conhecida de posições. Valide o embarque, a aproximação e a descida com a tela bloqueada. Cada estágio deve alertar uma vez. Encerre a sessão e confirme que o GPS para. |
| Aparência | Repita os fluxos em tema claro, escuro e alto contraste, com a fonte ampliada no sistema. |

Use o Accessibility Scanner para complementar a validação por toque, gestos e escuta. Antes da distribuição, valide os fluxos principais com usuários no piloto da ASAC.
