/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The chat's own words in the person's language: the composer's
 * placeholder and buttons, its error sentences, the tool lines and the tool
 * cards, the approvals, and the assistant's balloon — said in the six
 * languages the agent's composer is said in (`interfaceWords`).
 *
 * The chat reads them in the language its host says (`ChatLanguage`, which
 * `AgentRenderer` and the embed set from their `language`), else in the first
 * the browser prefers that is here, else in English: as an agent's own
 * words are picked (`agents/agents/language`).
 *
 * Pure: no React ({@link useChatWords} is in `ChatLanguage`).
 *
 * @module chat/words
 */

import { pickLanguage } from '../agents/agents/language';

/** A tool line's words around the tool's name: "Using " list_invoices "…". */
export type AroundName = { before: string; after: string };

/** What the chat says itself, in one language. */
export type ChatWords = {
  // The composer.
  /** The prompt's placeholder in an Agent workspace. */
  placeholder: string;
  /** The prompt's placeholder when nothing else says one. */
  typeMessage: string;
  /** The prompt's name for a screen reader. */
  messageInput: string;
  send: string;
  stop: string;
  /**
   * What the stop button says in a conversation that is a session: there,
   * stopping the turn pauses the session — it waits to be resumed.
   */
  pauseSession: string;
  pauseKernelBusy: string;
  /** The starters under the prompt, for a screen reader. */
  suggestedPrompts: string;
  /** A demo's shared key has run out. */
  demoKeyExpired: string;
  /** The person's key has run out. */
  keyExpired: string;
  /**
   * No runtime is assigned to the conversation on Datalayer (the pool had
   * none, or its launch was refused), with why: nothing is sent.
   */
  noRuntime: (reason: string) => string;
  /** Its runtime is still being assigned: nothing is sent until it is. */
  runtimeStarting: string;
  /** The empty chat's title. */
  startConversation: string;
  /** The empty chat's line when it has no starters. */
  sendToBegin: string;
  copyTurn: string;
  /** The balloon's words, copied whole. */
  copyWords: string;
  removeTurn: string;
  /** What the agent says when its answer failed. */
  error: (message: string) => string;
  /** While the agent thinks, in the balloon. */
  thinking: string;
  // The tool cards.
  toolPreparing: string;
  toolExecuting: string;
  toolComplete: string;
  toolExecutionFailed: string;
  toolCodeError: string;
  toolExited: string;
  toolFailed: string;
  awaitingApproval: string;
  noParameters: string;
  /** More arguments than the summary shows: "(+2 more)". */
  moreArguments: (count: number) => string;
  parameters: string;
  result: string;
  executionError: string;
  executionErrorWhy: string;
  errorHeading: string;
  processExited: string;
  exitedWithCode: (code: number | string) => string;
  nonZeroExit: string;
  // The tool lines (the balloon's, and a screen reader's).
  toolRunning: AroundName;
  toolDone: AroundName;
  toolFailedLine: AroundName;
  // Approvals.
  approve: string;
  /** *Approve*, when the approval stands for its tool in the conversation. */
  approveForConversation: string;
  /** What approving does beyond the call, naming the tool. */
  approvalStands: (tool: string) => string;
  deny: string;
  approveAll: string;
  approvalNeeded: string;
  approvedRunning: string;
  approvedElsewhere: string;
  deniedWontRun: string;
  decidedElsewhere: string;
  approvalsPending: (count: number) => string;
  toolApprovalsPending: string;
  collapse: string;
  review: string;
  dismiss: string;
  approvalTitle: string;
  arguments: string;
  // Said of the arguments shown cut, before their names.
  argumentsCut: string;
  approvalWarning: string;
  // A third party's grant a tool waits for.
  connectToContinue: (provider: string) => string;
  connectAsks: (agent: string, scopes: string) => string;
  connect: string;
  decline: string;
  // A turn that went without what its agent reaches in the person's name.
  actingGoesWithout: (agent: string, servers: string) => string;
  actingWhy: (agent: string) => string;
  actingLet: string;
  actingGiven: (agent: string, until: string) => string;
  // The assistant's balloon.
  /** An approval waits and cannot be answered in the balloon itself. */
  waitingOpen: string;
  /** Its invitation when the conversation opens in a panel. */
  clickToOpen: string;
  /** Its invitation when the conversation is on the page, its composer below. */
  clickToWrite: string;
  /** Clicked while its composer cannot be typed in yet. */
  notReadyToWrite: string;
  /** The × that hides the balloon. */
  hideBalloon: string;
  /** Its balloon's prompt (the chat's composer, standing there): its name. */
  writeToMe: string;
  /** Said in the chat where its composer was, while it stands in the balloon. */
  composerAway: string;
  /** Brings the composer back from the balloon to the chat. */
  composerBack: string;
  /** It waits on the person's yes. */
  waitingForYou: string;
  /** Its deployment is paused. */
  paused: string;
  /** How many more approvals wait: "2 more". */
  moreWaiting: (count: number) => string;
  showMore: string;
  showLess: string;
  now: string;
  conversation: string;
  suggestions: string;
  expandConversation: string;
  expand: string;
  expandWhat: (what: string) => string;
  theVisual: string;
  /** The floating button's tooltip. */
  talkTo: (name: string) => string;
};

/** The chat's words, by language. Another language reads English. */
export const CHAT_WORDS: Record<string, ChatWords> = {
  en: {
    placeholder: 'Ask anything, type / for commands or @ for mention',
    typeMessage: 'Type a message...',
    messageInput: 'Message input',
    send: 'Send',
    stop: 'Stop',
    pauseSession:
      'Pause the session: what runs stops, and the conversation is kept to be resumed',
    pauseKernelBusy: 'Pause (kernel busy)',
    suggestedPrompts: 'Suggested prompts',
    demoKeyExpired:
      'This demo runs on a shared key, and its time is up. Sign in to keep going.',
    keyExpired: 'Your key has expired. Sign in to keep going.',
    // Short: "Can’t send." and why.
    noRuntime: reason =>
      reason
        ? `Can’t send. ${reason}`
        : 'Can’t send: no runtime is assigned to this conversation.',
    runtimeStarting: 'Its runtime is being assigned: you can send once it is.',
    startConversation: 'Start a conversation',
    sendToBegin: 'Send a message to begin chatting',
    copyTurn: 'Copy this turn',
    copyWords: 'Copy the words',
    removeTurn: 'Remove this turn',
    error: message => `Error: ${message}`,
    thinking: 'Thinking…',
    toolPreparing: 'Preparing...',
    toolExecuting: 'Executing...',
    toolComplete: 'Complete',
    toolExecutionFailed: 'Execution Failed',
    toolCodeError: 'Code Error',
    toolExited: 'Exited',
    toolFailed: 'Failed',
    awaitingApproval: 'Awaiting Approval',
    noParameters: 'No parameters',
    moreArguments: count => `(+${count} more)`,
    parameters: 'Parameters',
    result: 'Result',
    executionError: 'Execution Error',
    executionErrorWhy:
      'The sandbox or execution environment failed to run the code.',
    errorHeading: 'Error',
    processExited: 'Process Exited',
    exitedWithCode: code => `Process exited with code ${code}`,
    nonZeroExit: 'The code called sys.exit() with a non-zero exit code.',
    toolRunning: { before: 'Using ', after: '…' },
    toolDone: { before: 'Done: ', after: '' },
    toolFailedLine: { before: '', after: ' failed' },
    approve: 'Approve',
    approveForConversation: 'Approve for this conversation',
    approvalStands: tool =>
      `${tool} runs without asking again in this conversation.`,
    deny: 'Deny',
    approveAll: 'Approve all',
    approvalNeeded: 'This tool requires your approval to run.',
    approvedRunning: 'Approved. Executing tool.',
    approvedElsewhere: 'Approved from sidebar.',
    deniedWontRun: 'Denied. Tool will not run.',
    decidedElsewhere: 'Decision came from sidebar.',
    approvalsPending: count =>
      `${count} tool ${count === 1 ? 'approval' : 'approvals'} pending`,
    toolApprovalsPending: 'Tool approvals pending',
    collapse: 'Collapse',
    review: 'Review',
    dismiss: 'Dismiss',
    approvalTitle: 'Tool Approval Required',
    arguments: 'Arguments:',
    argumentsCut: 'Only the beginning is shown',
    approvalWarning:
      'This tool will perform an action on your behalf. Please review the arguments before approving.',
    connectToContinue: provider => `Connect ${provider} to continue`,
    connectAsks: (agent, scopes) => `${agent} asks for access to ${scopes}.`,
    connect: 'Connect',
    decline: 'Decline',
    actingGoesWithout: (agent, servers) =>
      `${agent} may not act in your name yet: this turn went without ${servers}.`,
    actingWhy: agent =>
      `These services are reached in your own name, so each sees who is asking and applies your rights. ${agent} does so only once you let it, for 90 days; you end it in Settings → In your name.`,
    actingLet: 'Let it act in my name',
    actingGiven: (agent, until) =>
      `${agent} may act in your name until ${until}. Ask again.`,
    waitingOpen: 'Waiting for you — open the conversation to answer.',
    clickToOpen: 'Click me to open the conversation.',
    clickToWrite: 'Click me to write to me.',
    notReadyToWrite: 'You can write to me as soon as I am ready.',
    hideBalloon: 'Hide the balloon',
    writeToMe: 'Write to me…',
    composerAway: 'The prompt is open beside the avatar.',
    composerBack: 'Write here',
    waitingForYou: 'Waiting for you',
    paused: 'Paused — it answers again once it is resumed.',
    moreWaiting: count => `${count} more`,
    showMore: 'more',
    showLess: 'less',
    now: 'Now',
    conversation: 'Conversation',
    suggestions: 'Suggestions',
    expandConversation: 'Expand the conversation',
    expand: 'Expand',
    expandWhat: what => `Expand ${what}`,
    theVisual: 'the visual',
    talkTo: name => `Talk to ${name}`,
  },
  fr: {
    placeholder:
      'Demandez ce que vous voulez, tapez / pour les commandes ou @ pour mentionner',
    typeMessage: 'Écrivez un message...',
    messageInput: 'Saisie du message',
    send: 'Envoyer',
    stop: 'Arrêter',
    pauseSession:
      'Mettre la session en pause : ce qui tourne s’arrête, et la conversation est gardée pour être reprise',
    pauseKernelBusy: 'Pause (noyau occupé)',
    suggestedPrompts: 'Suggestions de questions',
    demoKeyExpired:
      'Cette démo utilise une clé partagée, et son temps est écoulé. Connectez-vous pour continuer.',
    keyExpired: 'Votre clé a expiré. Connectez-vous pour continuer.',
    noRuntime: reason =>
      `Aucun runtime n’est attribué à cette conversation : rien ne peut être envoyé. ${reason}`,
    runtimeStarting:
      'Son runtime est en cours d’attribution : vous pourrez envoyer une fois qu’il le sera.',
    startConversation: 'Commencer une conversation',
    sendToBegin: 'Envoyez un message pour commencer',
    copyTurn: 'Copier cet échange',
    copyWords: 'Copier les mots',
    removeTurn: 'Supprimer cet échange',
    error: message => `Erreur : ${message}`,
    thinking: 'Réflexion…',
    toolPreparing: 'Préparation...',
    toolExecuting: 'Exécution...',
    toolComplete: 'Terminé',
    toolExecutionFailed: 'Échec de l’exécution',
    toolCodeError: 'Erreur dans le code',
    toolExited: 'Arrêté',
    toolFailed: 'Échec',
    awaitingApproval: 'En attente d’approbation',
    noParameters: 'Aucun paramètre',
    moreArguments: count => `(+${count} de plus)`,
    parameters: 'Paramètres',
    result: 'Résultat',
    executionError: 'Erreur d’exécution',
    executionErrorWhy:
      'Le bac à sable ou l’environnement d’exécution n’a pas pu exécuter le code.',
    errorHeading: 'Erreur',
    processExited: 'Processus arrêté',
    exitedWithCode: code => `Le processus s’est arrêté avec le code ${code}`,
    nonZeroExit: 'Le code a appelé sys.exit() avec un code de sortie non nul.',
    toolRunning: { before: 'Utilise ', after: '…' },
    toolDone: { before: 'Terminé : ', after: '' },
    toolFailedLine: { before: '', after: ' a échoué' },
    approve: 'Approuver',
    approveForConversation: 'Approuver pour cette conversation',
    approvalStands: tool =>
      `${tool} s’exécute sans redemander dans cette conversation.`,
    deny: 'Refuser',
    approveAll: 'Tout approuver',
    approvalNeeded: 'Cet outil a besoin de votre approbation pour s’exécuter.',
    approvedRunning: 'Approuvé. Exécution de l’outil.',
    approvedElsewhere: 'Approuvé depuis le panneau latéral.',
    deniedWontRun: 'Refusé. L’outil ne s’exécutera pas.',
    decidedElsewhere: 'Décision prise depuis le panneau latéral.',
    approvalsPending: count =>
      count === 1
        ? '1 approbation d’outil en attente'
        : `${count} approbations d’outil en attente`,
    toolApprovalsPending: 'Approbations d’outil en attente',
    collapse: 'Réduire',
    review: 'Examiner',
    dismiss: 'Fermer',
    approvalTitle: 'Approbation d’outil requise',
    arguments: 'Arguments :',
    argumentsCut: 'Seul le début est affiché',
    approvalWarning:
      'Cet outil va agir en votre nom. Vérifiez ses arguments avant de l’approuver.',
    connectToContinue: provider => `Connectez ${provider} pour continuer`,
    connectAsks: (agent, scopes) => `${agent} demande l’accès à ${scopes}.`,
    connect: 'Connecter',
    decline: 'Refuser',
    actingGoesWithout: (agent, servers) =>
      `${agent} ne peut pas encore agir en votre nom : ce tour s’est fait sans ${servers}.`,
    actingWhy: agent =>
      `Ces services sont joints en votre propre nom : chacun voit qui demande et applique vos droits. ${agent} ne le fait qu’une fois que vous l’y autorisez, pour 90 jours ; vous y mettez fin dans Paramètres → En votre nom.`,
    actingLet: 'Le laisser agir en mon nom',
    actingGiven: (agent, until) =>
      `${agent} peut agir en votre nom jusqu’au ${until}. Redemandez.`,
    waitingOpen: 'Il vous attend — ouvrez la conversation pour répondre.',
    clickToOpen: 'Cliquez sur moi pour ouvrir la conversation.',
    clickToWrite: 'Cliquez sur moi pour m’écrire.',
    notReadyToWrite: 'Vous pourrez m’écrire dès que je serai prêt.',
    hideBalloon: 'Masquer la bulle',
    writeToMe: 'Écrivez-moi…',
    composerAway: 'La saisie est ouverte près de l’avatar.',
    composerBack: 'Écrire ici',
    waitingForYou: 'Il vous attend',
    paused: 'En pause — il répondra de nouveau une fois relancé.',
    moreWaiting: count => `${count} de plus`,
    showMore: 'plus',
    showLess: 'moins',
    now: 'Maintenant',
    conversation: 'Conversation',
    suggestions: 'Suggestions',
    expandConversation: 'Agrandir la conversation',
    expand: 'Agrandir',
    expandWhat: what => `Agrandir ${what}`,
    theVisual: 'le visuel',
    talkTo: name => `Parler à ${name}`,
  },
  es: {
    placeholder:
      'Pregunta lo que quieras, escribe / para comandos o @ para mencionar',
    typeMessage: 'Escribe un mensaje...',
    messageInput: 'Entrada del mensaje',
    send: 'Enviar',
    stop: 'Detener',
    pauseSession:
      'Pausar la sesión: lo que se ejecuta se detiene y la conversación se guarda para reanudarla',
    pauseKernelBusy: 'Pausa (kernel ocupado)',
    suggestedPrompts: 'Preguntas sugeridas',
    demoKeyExpired:
      'Esta demo usa una clave compartida y su tiempo se ha agotado. Inicia sesión para continuar.',
    keyExpired: 'Tu clave ha caducado. Inicia sesión para continuar.',
    noRuntime: reason =>
      `No hay ningún runtime asignado a esta conversación, así que no se puede enviar nada. ${reason}`,
    runtimeStarting:
      'Se le está asignando un runtime: podrás enviar cuando lo tenga.',
    startConversation: 'Empieza una conversación',
    sendToBegin: 'Envía un mensaje para empezar',
    copyTurn: 'Copiar este turno',
    copyWords: 'Copiar las palabras',
    removeTurn: 'Eliminar este turno',
    error: message => `Error: ${message}`,
    thinking: 'Pensando…',
    toolPreparing: 'Preparando...',
    toolExecuting: 'Ejecutando...',
    toolComplete: 'Completado',
    toolExecutionFailed: 'Falló la ejecución',
    toolCodeError: 'Error en el código',
    toolExited: 'Terminado',
    toolFailed: 'Falló',
    awaitingApproval: 'Esperando aprobación',
    noParameters: 'Sin parámetros',
    moreArguments: count => `(+${count} más)`,
    parameters: 'Parámetros',
    result: 'Resultado',
    executionError: 'Error de ejecución',
    executionErrorWhy:
      'El sandbox o el entorno de ejecución no pudo ejecutar el código.',
    errorHeading: 'Error',
    processExited: 'Proceso terminado',
    exitedWithCode: code => `El proceso terminó con el código ${code}`,
    nonZeroExit:
      'El código llamó a sys.exit() con un código de salida distinto de cero.',
    toolRunning: { before: 'Usando ', after: '…' },
    toolDone: { before: 'Hecho: ', after: '' },
    toolFailedLine: { before: '', after: ' falló' },
    approve: 'Aprobar',
    approveForConversation: 'Aprobar para esta conversación',
    approvalStands: tool =>
      `${tool} se ejecuta sin volver a preguntar en esta conversación.`,
    deny: 'Rechazar',
    approveAll: 'Aprobar todo',
    approvalNeeded: 'Esta herramienta necesita tu aprobación para ejecutarse.',
    approvedRunning: 'Aprobado. Ejecutando la herramienta.',
    approvedElsewhere: 'Aprobado desde el panel lateral.',
    deniedWontRun: 'Rechazado. La herramienta no se ejecutará.',
    decidedElsewhere: 'Decisión tomada desde el panel lateral.',
    approvalsPending: count =>
      count === 1
        ? '1 aprobación de herramienta pendiente'
        : `${count} aprobaciones de herramientas pendientes`,
    toolApprovalsPending: 'Aprobaciones de herramientas pendientes',
    collapse: 'Contraer',
    review: 'Revisar',
    dismiss: 'Cerrar',
    approvalTitle: 'Se necesita aprobar la herramienta',
    arguments: 'Argumentos:',
    argumentsCut: 'Solo se muestra el principio',
    approvalWarning:
      'Esta herramienta actuará en tu nombre. Revisa sus argumentos antes de aprobarla.',
    connectToContinue: provider => `Conecta ${provider} para continuar`,
    connectAsks: (agent, scopes) => `${agent} pide acceso a ${scopes}.`,
    connect: 'Conectar',
    decline: 'Rechazar',
    actingGoesWithout: (agent, servers) =>
      `${agent} aún no puede actuar en tu nombre: este turno se hizo sin ${servers}.`,
    actingWhy: agent =>
      `Estos servicios se alcanzan en tu propio nombre: cada uno ve quién pregunta y aplica tus derechos. ${agent} solo lo hace cuando se lo permites, durante 90 días; lo terminas en Ajustes → En tu nombre.`,
    actingLet: 'Dejar que actúe en mi nombre',
    actingGiven: (agent, until) =>
      `${agent} puede actuar en tu nombre hasta el ${until}. Vuelve a preguntar.`,
    waitingOpen: 'Te está esperando: abre la conversación para responder.',
    clickToOpen: 'Haz clic en mí para abrir la conversación.',
    clickToWrite: 'Haz clic en mí para escribirme.',
    notReadyToWrite: 'Podrás escribirme en cuanto esté listo.',
    hideBalloon: 'Ocultar el globo',
    writeToMe: 'Escríbeme…',
    composerAway: 'El mensaje se escribe junto al avatar.',
    composerBack: 'Escribir aquí',
    waitingForYou: 'Te está esperando',
    paused: 'En pausa: responderá de nuevo cuando se reanude.',
    moreWaiting: count => `${count} más`,
    showMore: 'más',
    showLess: 'menos',
    now: 'Ahora',
    conversation: 'Conversación',
    suggestions: 'Sugerencias',
    expandConversation: 'Ampliar la conversación',
    expand: 'Ampliar',
    expandWhat: what => `Ampliar ${what}`,
    theVisual: 'el visual',
    talkTo: name => `Hablar con ${name}`,
  },
  de: {
    placeholder: 'Frag, was du willst – / für Befehle, @ zum Erwähnen',
    typeMessage: 'Nachricht schreiben...',
    messageInput: 'Nachrichteneingabe',
    send: 'Senden',
    stop: 'Stoppen',
    pauseSession:
      'Sitzung pausieren: was läuft, hält an, und das Gespräch bleibt zum Fortsetzen erhalten',
    pauseKernelBusy: 'Pause (Kernel beschäftigt)',
    suggestedPrompts: 'Vorgeschlagene Fragen',
    demoKeyExpired:
      'Diese Demo läuft mit einem geteilten Schlüssel, und ihre Zeit ist abgelaufen. Melde dich an, um weiterzumachen.',
    keyExpired:
      'Dein Schlüssel ist abgelaufen. Melde dich an, um weiterzumachen.',
    noRuntime: reason =>
      `Diesem Gespräch ist keine Runtime zugewiesen, daher kann nichts gesendet werden. ${reason}`,
    runtimeStarting:
      'Eine Runtime wird zugewiesen: Du kannst senden, sobald sie da ist.',
    startConversation: 'Ein Gespräch beginnen',
    sendToBegin: 'Sende eine Nachricht, um zu beginnen',
    copyTurn: 'Diesen Austausch kopieren',
    copyWords: 'Die Worte kopieren',
    removeTurn: 'Diesen Austausch entfernen',
    error: message => `Fehler: ${message}`,
    thinking: 'Denkt nach…',
    toolPreparing: 'Wird vorbereitet...',
    toolExecuting: 'Wird ausgeführt...',
    toolComplete: 'Fertig',
    toolExecutionFailed: 'Ausführung fehlgeschlagen',
    toolCodeError: 'Fehler im Code',
    toolExited: 'Beendet',
    toolFailed: 'Fehlgeschlagen',
    awaitingApproval: 'Wartet auf Freigabe',
    noParameters: 'Keine Parameter',
    moreArguments: count => `(+${count} weitere)`,
    parameters: 'Parameter',
    result: 'Ergebnis',
    executionError: 'Ausführungsfehler',
    executionErrorWhy:
      'Die Sandbox oder die Ausführungsumgebung konnte den Code nicht ausführen.',
    errorHeading: 'Fehler',
    processExited: 'Prozess beendet',
    exitedWithCode: code => `Der Prozess wurde mit Code ${code} beendet`,
    nonZeroExit:
      'Der Code hat sys.exit() mit einem Exit-Code ungleich null aufgerufen.',
    toolRunning: { before: 'Verwendet ', after: '…' },
    toolDone: { before: 'Fertig: ', after: '' },
    toolFailedLine: { before: '', after: ' fehlgeschlagen' },
    approve: 'Freigeben',
    approveForConversation: 'Für diese Unterhaltung freigeben',
    approvalStands: tool =>
      `${tool} läuft in dieser Unterhaltung ohne weitere Nachfrage.`,
    deny: 'Ablehnen',
    approveAll: 'Alle freigeben',
    approvalNeeded: 'Dieses Werkzeug braucht deine Freigabe, um zu laufen.',
    approvedRunning: 'Freigegeben. Das Werkzeug wird ausgeführt.',
    approvedElsewhere: 'In der Seitenleiste freigegeben.',
    deniedWontRun: 'Abgelehnt. Das Werkzeug wird nicht ausgeführt.',
    decidedElsewhere: 'In der Seitenleiste entschieden.',
    approvalsPending: count =>
      count === 1
        ? '1 Werkzeugfreigabe ausstehend'
        : `${count} Werkzeugfreigaben ausstehend`,
    toolApprovalsPending: 'Werkzeugfreigaben ausstehend',
    collapse: 'Einklappen',
    review: 'Prüfen',
    dismiss: 'Schließen',
    approvalTitle: 'Werkzeugfreigabe erforderlich',
    arguments: 'Argumente:',
    argumentsCut: 'Nur der Anfang wird gezeigt',
    approvalWarning:
      'Dieses Werkzeug handelt in deinem Namen. Prüfe seine Argumente, bevor du es freigibst.',
    connectToContinue: provider => `${provider} verbinden, um fortzufahren`,
    connectAsks: (agent, scopes) => `${agent} bittet um Zugriff auf ${scopes}.`,
    connect: 'Verbinden',
    decline: 'Ablehnen',
    actingGoesWithout: (agent, servers) =>
      `${agent} darf noch nicht in Ihrem Namen handeln: Dieser Zug lief ohne ${servers}.`,
    actingWhy: agent =>
      `Diese Dienste werden in Ihrem eigenen Namen erreicht: Jeder sieht, wer fragt, und wendet Ihre Rechte an. ${agent} tut das erst, wenn Sie es erlauben, für 90 Tage; Sie beenden es unter Einstellungen → In Ihrem Namen.`,
    actingLet: 'In meinem Namen handeln lassen',
    actingGiven: (agent, until) =>
      `${agent} darf bis ${until} in Ihrem Namen handeln. Fragen Sie erneut.`,
    waitingOpen: 'Wartet auf dich – öffne das Gespräch, um zu antworten.',
    clickToOpen: 'Klick mich an, um das Gespräch zu öffnen.',
    clickToWrite: 'Klick mich an, um mir zu schreiben.',
    notReadyToWrite: 'Du kannst mir schreiben, sobald ich bereit bin.',
    hideBalloon: 'Sprechblase ausblenden',
    writeToMe: 'Schreib mir…',
    composerAway: 'Die Eingabe ist beim Avatar geöffnet.',
    composerBack: 'Hier schreiben',
    waitingForYou: 'Wartet auf dich',
    paused: 'Pausiert – antwortet wieder, sobald es fortgesetzt wird.',
    moreWaiting: count => `${count} weitere`,
    showMore: 'mehr',
    showLess: 'weniger',
    now: 'Jetzt',
    conversation: 'Gespräch',
    suggestions: 'Vorschläge',
    expandConversation: 'Gespräch vergrößern',
    expand: 'Vergrößern',
    expandWhat: what => `${what} vergrößern`,
    theVisual: 'die Darstellung',
    talkTo: name => `Mit ${name} sprechen`,
  },
  it: {
    placeholder:
      'Chiedi quello che vuoi, digita / per i comandi o @ per menzionare',
    typeMessage: 'Scrivi un messaggio...',
    messageInput: 'Campo del messaggio',
    send: 'Invia',
    stop: 'Interrompi',
    pauseSession:
      'Metti in pausa la sessione: ciò che è in corso si ferma e la conversazione resta da riprendere',
    pauseKernelBusy: 'Pausa (kernel occupato)',
    suggestedPrompts: 'Domande suggerite',
    demoKeyExpired:
      'Questa demo usa una chiave condivisa e il suo tempo è scaduto. Accedi per continuare.',
    keyExpired: 'La tua chiave è scaduta. Accedi per continuare.',
    noRuntime: reason =>
      `Nessun runtime è assegnato a questa conversazione, quindi non si può inviare nulla. ${reason}`,
    runtimeStarting:
      'Gli si sta assegnando un runtime: potrai inviare appena sarà pronto.',
    startConversation: 'Inizia una conversazione',
    sendToBegin: 'Invia un messaggio per iniziare',
    copyTurn: 'Copia questo scambio',
    copyWords: 'Copia le parole',
    removeTurn: 'Rimuovi questo scambio',
    error: message => `Errore: ${message}`,
    thinking: 'Sta pensando…',
    toolPreparing: 'Preparazione...',
    toolExecuting: 'Esecuzione...',
    toolComplete: 'Completato',
    toolExecutionFailed: 'Esecuzione non riuscita',
    toolCodeError: 'Errore nel codice',
    toolExited: 'Terminato',
    toolFailed: 'Non riuscito',
    awaitingApproval: 'In attesa di approvazione',
    noParameters: 'Nessun parametro',
    moreArguments: count => `(+${count} altri)`,
    parameters: 'Parametri',
    result: 'Risultato',
    executionError: 'Errore di esecuzione',
    executionErrorWhy:
      'La sandbox o l’ambiente di esecuzione non è riuscito a eseguire il codice.',
    errorHeading: 'Errore',
    processExited: 'Processo terminato',
    exitedWithCode: code => `Il processo è terminato con il codice ${code}`,
    nonZeroExit:
      'Il codice ha chiamato sys.exit() con un codice di uscita diverso da zero.',
    toolRunning: { before: 'Usa ', after: '…' },
    toolDone: { before: 'Fatto: ', after: '' },
    toolFailedLine: { before: '', after: ' non riuscito' },
    approve: 'Approva',
    approveForConversation: 'Approva per questa conversazione',
    approvalStands: tool =>
      `${tool} viene eseguito senza chiedere di nuovo in questa conversazione.`,
    deny: 'Rifiuta',
    approveAll: 'Approva tutto',
    approvalNeeded:
      'Questo strumento ha bisogno della tua approvazione per essere eseguito.',
    approvedRunning: 'Approvato. Esecuzione dello strumento.',
    approvedElsewhere: 'Approvato dal pannello laterale.',
    deniedWontRun: 'Rifiutato. Lo strumento non verrà eseguito.',
    decidedElsewhere: 'Decisione presa dal pannello laterale.',
    approvalsPending: count =>
      count === 1
        ? '1 approvazione di strumento in attesa'
        : `${count} approvazioni di strumenti in attesa`,
    toolApprovalsPending: 'Approvazioni di strumenti in attesa',
    collapse: 'Comprimi',
    review: 'Esamina',
    dismiss: 'Chiudi',
    approvalTitle: 'Approvazione dello strumento richiesta',
    arguments: 'Argomenti:',
    argumentsCut: 'È mostrato solo l’inizio',
    approvalWarning:
      'Questo strumento agirà per tuo conto. Controlla i suoi argomenti prima di approvarlo.',
    connectToContinue: provider => `Collega ${provider} per continuare`,
    connectAsks: (agent, scopes) => `${agent} chiede l’accesso a ${scopes}.`,
    connect: 'Collega',
    decline: 'Rifiuta',
    actingGoesWithout: (agent, servers) =>
      `${agent} non può ancora agire a tuo nome: questo turno è andato senza ${servers}.`,
    actingWhy: agent =>
      `Questi servizi sono raggiunti a tuo nome: ciascuno vede chi chiede e applica i tuoi diritti. ${agent} lo fa solo dopo che glielo permetti, per 90 giorni; lo termini in Impostazioni → A tuo nome.`,
    actingLet: 'Lascialo agire a mio nome',
    actingGiven: (agent, until) =>
      `${agent} può agire a tuo nome fino al ${until}. Chiedi di nuovo.`,
    waitingOpen: 'Ti sta aspettando: apri la conversazione per rispondere.',
    clickToOpen: 'Cliccami per aprire la conversazione.',
    clickToWrite: 'Cliccami per scrivermi.',
    notReadyToWrite: 'Potrai scrivermi appena sarò pronto.',
    hideBalloon: 'Nascondi il fumetto',
    writeToMe: 'Scrivimi…',
    composerAway: 'Il messaggio si scrive accanto all’avatar.',
    composerBack: 'Scrivi qui',
    waitingForYou: 'Ti sta aspettando',
    paused: 'In pausa: risponderà di nuovo quando verrà ripreso.',
    moreWaiting: count => `altri ${count}`,
    showMore: 'altro',
    showLess: 'meno',
    now: 'Ora',
    conversation: 'Conversazione',
    suggestions: 'Suggerimenti',
    expandConversation: 'Espandi la conversazione',
    expand: 'Espandi',
    expandWhat: what => `Espandi ${what}`,
    theVisual: 'la visualizzazione',
    talkTo: name => `Parla con ${name}`,
  },
  pt: {
    placeholder:
      'Pergunte o que quiser, digite / para comandos ou @ para mencionar',
    typeMessage: 'Escreva uma mensagem...',
    messageInput: 'Campo da mensagem',
    send: 'Enviar',
    stop: 'Parar',
    pauseSession:
      'Pausar a sessão: o que está em curso para e a conversa fica guardada para ser retomada',
    pauseKernelBusy: 'Pausar (kernel ocupado)',
    suggestedPrompts: 'Perguntas sugeridas',
    demoKeyExpired:
      'Esta demonstração usa uma chave compartilhada e o tempo dela acabou. Entre para continuar.',
    keyExpired: 'Sua chave expirou. Entre para continuar.',
    noRuntime: reason =>
      `Nenhum runtime está atribuído a esta conversa, então nada pode ser enviado. ${reason}`,
    runtimeStarting:
      'Um runtime está sendo atribuído: você poderá enviar assim que estiver.',
    startConversation: 'Comece uma conversa',
    sendToBegin: 'Envie uma mensagem para começar',
    copyTurn: 'Copiar esta troca',
    copyWords: 'Copiar as palavras',
    removeTurn: 'Remover esta troca',
    error: message => `Erro: ${message}`,
    thinking: 'Pensando…',
    toolPreparing: 'Preparando...',
    toolExecuting: 'Executando...',
    toolComplete: 'Concluído',
    toolExecutionFailed: 'Falha na execução',
    toolCodeError: 'Erro no código',
    toolExited: 'Encerrado',
    toolFailed: 'Falhou',
    awaitingApproval: 'Aguardando aprovação',
    noParameters: 'Sem parâmetros',
    moreArguments: count => `(+${count} mais)`,
    parameters: 'Parâmetros',
    result: 'Resultado',
    executionError: 'Erro de execução',
    executionErrorWhy:
      'O sandbox ou o ambiente de execução não conseguiu executar o código.',
    errorHeading: 'Erro',
    processExited: 'Processo encerrado',
    exitedWithCode: code => `O processo terminou com o código ${code}`,
    nonZeroExit:
      'O código chamou sys.exit() com um código de saída diferente de zero.',
    toolRunning: { before: 'Usando ', after: '…' },
    toolDone: { before: 'Concluído: ', after: '' },
    toolFailedLine: { before: '', after: ' falhou' },
    approve: 'Aprovar',
    approveForConversation: 'Aprovar para esta conversa',
    approvalStands: tool =>
      `${tool} é executada sem perguntar de novo nesta conversa.`,
    deny: 'Recusar',
    approveAll: 'Aprovar tudo',
    approvalNeeded:
      'Esta ferramenta precisa da sua aprovação para ser executada.',
    approvedRunning: 'Aprovado. Executando a ferramenta.',
    approvedElsewhere: 'Aprovado pelo painel lateral.',
    deniedWontRun: 'Recusado. A ferramenta não será executada.',
    decidedElsewhere: 'Decisão tomada pelo painel lateral.',
    approvalsPending: count =>
      count === 1
        ? '1 aprovação de ferramenta pendente'
        : `${count} aprovações de ferramentas pendentes`,
    toolApprovalsPending: 'Aprovações de ferramentas pendentes',
    collapse: 'Recolher',
    review: 'Revisar',
    dismiss: 'Fechar',
    approvalTitle: 'Aprovação da ferramenta necessária',
    arguments: 'Argumentos:',
    argumentsCut: 'Só o início é mostrado',
    approvalWarning:
      'Esta ferramenta vai agir em seu nome. Revise os argumentos antes de aprovar.',
    connectToContinue: provider => `Conecte ${provider} para continuar`,
    connectAsks: (agent, scopes) => `${agent} pede acesso a ${scopes}.`,
    connect: 'Conectar',
    decline: 'Recusar',
    actingGoesWithout: (agent, servers) =>
      `${agent} ainda não pode agir em seu nome: este turno seguiu sem ${servers}.`,
    actingWhy: agent =>
      `Estes serviços são alcançados em seu próprio nome: cada um vê quem pergunta e aplica os seus direitos. ${agent} só o faz depois de você permitir, por 90 dias; termina em Definições → Em seu nome.`,
    actingLet: 'Deixar agir em meu nome',
    actingGiven: (agent, until) =>
      `${agent} pode agir em seu nome até ${until}. Pergunte de novo.`,
    waitingOpen: 'Esperando por você — abra a conversa para responder.',
    clickToOpen: 'Clique em mim para abrir a conversa.',
    clickToWrite: 'Clique em mim para me escrever.',
    notReadyToWrite: 'Você poderá me escrever assim que eu estiver pronto.',
    hideBalloon: 'Ocultar o balão',
    writeToMe: 'Escreva para mim…',
    composerAway: 'A mensagem é escrita ao lado do avatar.',
    composerBack: 'Escrever aqui',
    waitingForYou: 'Esperando por você',
    paused: 'Em pausa — volta a responder quando for retomado.',
    moreWaiting: count => `mais ${count}`,
    showMore: 'mais',
    showLess: 'menos',
    now: 'Agora',
    conversation: 'Conversa',
    suggestions: 'Sugestões',
    expandConversation: 'Ampliar a conversa',
    expand: 'Ampliar',
    expandWhat: what => `Ampliar ${what}`,
    theVisual: 'o visual',
    talkTo: name => `Falar com ${name}`,
  },
};

/** The English words: what the chat says when nothing says a language. */
export const ENGLISH_CHAT_WORDS: ChatWords = CHAT_WORDS.en;

/**
 * The language the chat speaks to a person who prefers these, as BCP 47
 * tags them: the first it is said in (`fr-CA` reads `fr`), else English.
 */
export function chatLanguage(preferred: readonly string[]): string {
  return pickLanguage(Object.keys(CHAT_WORDS), preferred) ?? 'en';
}

/** The chat's words in a language: its own, else its language's, else English. */
export function chatWords(language: string | undefined): ChatWords {
  return CHAT_WORDS[chatLanguage(language ? [language] : [])];
}
