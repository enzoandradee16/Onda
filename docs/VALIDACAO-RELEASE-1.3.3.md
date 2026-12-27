# Validação local do ONDA 1.3.3

Esta preparação é somente local. Não foi publicada, enviada ao GitHub nem marcada com uma tag. O pacote de fontes inclui as alterações locais ainda não commitadas, identificadas nos manifestos.

## Verificações direcionadas realizadas

- Windows: testes de navegação na Biblioteca Local, preservação dos cards, persistência do índice e dos filtros, lista/grade e tamanhos dos cards passaram. A grade foi verificada em diferentes larguras, sem sobrepor a barra de rolagem.
- Windows: 28 testes direcionados de efeitos e reprodução passaram, incluindo áudio local, streaming HTTP de teste, continuidade durante a preparação, ganho e liberação da saída anterior antes do PCM com efeitos.
- Windows: medição com áudio sintético de 440 Hz confirmou a frequência com velocidade de 100%, reverb de 25% e transposição zero, com ambas as opções de manter tom.
- Busca compartilhada: execução de 49 testes terminou com 48 aprovações e um teste condicional de interface ignorado. Inclui prioridade Tema/Topic, alternativa em outros canais, compatibilidade e busca de áudio para reprodução, usando resultados simulados.
- Android: 120 testes unitários aprovados na validação desta versão. Os quatro testes instrumentados finais de áudio passaram no emulador, cobrindo áudio local, aplicação e desativação de efeitos, tratamento de erro, streaming HTTP local e busca no fim do PCM.
- Os APKs ARM64 e x86_64 foram assinados com a chave de produção e tiveram versão, certificado, arquiteturas e alinhamento ZIP de 16 KB conferidos.
- O portátil foi validado com seu código instalado e com o autoteste do executável. A preparação da release também executa os autotestes do instalador e do desinstalador e verifica ZIPs e hashes SHA-256.

## Pendências conhecidas

- A suíte completa de UI Android não está inteiramente aprovada: 63 classes, 212 resultados, com 162 aprovações, 43 falhas e sete testes condicionais ignorados. As falhas incluem seletores/expectativas antigos, fixtures de mídia e metadados, login externo e identificação do aplicativo isolado.
- Uma execução ampliada de 53 testes de reprodução do PC terminou com 44 aprovações, seis falhas e três erros. Inclui fixtures sem campos esperados, expectativas de fila e largura da interface e timeouts. Os testes direcionados das correções posteriores passaram; a suíte ampliada inteira não foi reexecutada após todas as correções.
- Não houve validação desta versão em aparelho Android ARM64 físico. Os testes de áudio usaram material sintético e servidor HTTP local; não houve avaliação auditiva de músicas específicas do usuário.

Os autotestes e a integridade dos pacotes não significam aprovação integral de todas as suítes da aplicação.
