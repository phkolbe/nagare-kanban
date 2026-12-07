import '@pampufa/ui/estilos.css'
import './nagare.css'
import './nagare-n3.css'

import { MODO } from './app/contexto'
import { segurarRodaNosPopups } from './componentes/rolagemDosPopups'

// Popup aberto segura a roda do mouse nos dois modos (NGK-138).
segurarRodaNosPopups()

// Um build, dois modos (N3), cada um no seu bloco (NGK-127): dentro da Pampufa a montagem e a do @pampufa/ui
// (login unico, /grupo-sr); fora dela, o Nagare monta o proprio roteador, a sessao local e o tema.
if (MODO === 'plataforma') {
  void import('./montarPlataforma').then((m) => m.montarPlataforma())
} else {
  void import('./montarSozinho').then((m) => m.montarSozinho())
}
