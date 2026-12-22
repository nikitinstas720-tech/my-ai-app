# Патч 3: уроки (обучение подсказками) и робот (запись и повтор нажатий).
# Запускается из patch2.py. Робот включается файлом macro.flag.

MAIN7 = r'''package com.example.llama

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Environment
import android.os.Process
import android.provider.AlarmClock
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.speech.RecognizerIntent
import android.text.Editable
import android.text.TextWatcher
import android.util.Log
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ListView
import android.widget.EditText
import android.widget.PopupMenu
import android.widget.TextView
import android.widget.Toast
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.arm.aichat.AiChat
import com.arm.aichat.InferenceEngine
import com.arm.aichat.gguf.GgufMetadata
import com.arm.aichat.gguf.GgufMetadataReader
import com.google.android.material.floatingactionbutton.FloatingActionButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.io.InputStream
import java.util.UUID

class MainActivity : AppCompatActivity() {

    private lateinit var ggufTv: TextView
    private lateinit var messagesRv: RecyclerView
    private lateinit var userInputEt: EditText
    private lateinit var userActionFab: FloatingActionButton
    private lateinit var attachBtn: ImageButton
    private lateinit var newChatBtn: ImageButton
    private lateinit var micBtn: ImageButton
    private lateinit var chatsBtn: Button

    private lateinit var engine: InferenceEngine
    private lateinit var store: ChatStore
    private lateinit var lessons: LessonStore
    private var namingShown = false
    private var generationJob: Job? = null

    private var isModelReady = false
    private var modelFile: File? = null
    private var modelTitle: String = ""
    private var currentChat: ChatStore.Chat? = null
    private var busy = false
    private var generating = false

    private val messages = mutableListOf<Message>()
    private val lastAssistantMsg = StringBuilder()
    private val messageAdapter = MessageAdapter(messages)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContentView(R.layout.activity_main)
        onBackPressedDispatcher.addCallback { Log.w(TAG, "Ignore back press for simplicity") }

        store = ChatStore(File(filesDir, "chats"))
        lessons = LessonStore(File(filesDir, "lessons.json"))
        ThinkFormat.show = prefs().getBoolean("show_think", false)

        ggufTv = findViewById(R.id.gguf)
        messagesRv = findViewById(R.id.messages)
        messagesRv.layoutManager = LinearLayoutManager(this).apply { stackFromEnd = true }
        messagesRv.adapter = messageAdapter
        userInputEt = findViewById(R.id.user_input)
        userActionFab = findViewById(R.id.fab)
        attachBtn = findViewById(R.id.btn_attach)
        newChatBtn = findViewById(R.id.btn_new_chat)
        micBtn = findViewById(R.id.btn_mic)
        chatsBtn = findViewById(R.id.btn_chats)

        lifecycleScope.launch(Dispatchers.Default) {
            engine = AiChat.getInferenceEngine(applicationContext)
            autoLoadModel()
        }

        userActionFab.setOnClickListener {
            if (generating) {
                generationJob?.cancel()
            } else if (isModelReady) {
                handleUserInput()
            } else {
                getContent.launch(arrayOf("*/*"))
            }
        }

        attachBtn.setOnClickListener {
            if (canAct()) showAttachMenu() else notReady()
        }
        micBtn.setOnClickListener {
            if (userInputEt.isEnabled) startVoice() else notReady()
        }
        newChatBtn.setOnClickListener {
            if (canAct()) {
                saveCurrent()
                val c = currentChat
                openChat(store.newChat(c?.sysName ?: "", c?.sysText ?: ""), true)
            } else {
                notReady()
            }
        }
        chatsBtn.setOnClickListener {
            if (canAct()) showChats() else notReady()
        }
    }

    private fun canAct() = isModelReady && !busy && userInputEt.isEnabled

    private fun notReady() {
        Toast.makeText(this, "Сначала выбери модель и дождись ответа", Toast.LENGTH_SHORT).show()
    }

    private fun prefs() = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun refreshStatus() {
        val chat = currentChat
        val sb = StringBuilder("Модель: " + modelTitle)
        if (chat != null) {
            sb.append("\nЧат: " + chat.title)
            if (chat.sysName.isNotEmpty()) {
                sb.append("\nФайл: " + chat.sysName + " (" + chat.sysText.length + " симв.)")
            }
        }
        ggufTv.text = sb.toString()
    }

    private val getContent = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        Log.i(TAG, "Selected file uri:\n $uri")
        uri?.let { handleSelectedModel(it) }
    }

    private val getText = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        uri?.let { handleSelectedText(it) }
    }

    private fun displayName(uri: Uri): String {
        contentResolver.query(uri, null, null, null, null)?.use { c ->
            val i = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if (i >= 0 && c.moveToFirst()) return c.getString(i)
        }
        return "файл.txt"
    }

    // ---------- Скрепка, промты, голос ----------

    private fun showAttachMenu() {
        val pm = PopupMenu(this, attachBtn)
        pm.menu.add(0, 1, 0, "Библиотека промтов")
        pm.menu.add(0, 2, 1, "Свой файл .txt")
        pm.menu.add(0, 3, 2, "Фото: распознать текст")
        pm.menu.add(0, 4, 3, "Сохранить код из ответа (.py)")
        pm.menu.add(0, 5, 4, "Копировать последний ответ")
        pm.menu.add(0, 6, 5, "Сменить модель")
        pm.menu.add(0, 7, 6, "Выйти и освободить память")
        pm.menu.add(0, 8, 7, if (ThinkFormat.show) "Размышления: скрыть" else "Размышления: показать")
        pm.menu.add(0, 9, 8, "Робот: учить действиям")
        pm.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                1 -> showPromptLibrary()
                2 -> getText.launch(arrayOf("text/*"))
                3 -> pickImage.launch("image/*")
                4 -> saveLastCode()
                5 -> copyLastAnswer()
                6 -> showModels()
                7 -> exitApp()
                8 -> toggleThink()
                9 -> showRobotDialog()
            }
            true
        }
        pm.show()
    }

    private fun showPromptLibrary() {
        val titles = PROMPTS.map { it.first }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Библиотека промтов")
            .setItems(titles) { _, which -> usePrompt(PROMPTS[which]) }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun usePrompt(p: Pair<String, String>) {
        val text = try {
            assets.open("prompts/" + p.second).bufferedReader(Charsets.UTF_8).use { it.readText() }.trim()
        } catch (e: Exception) {
            Log.e(TAG, "Cannot read prompt", e)
            null
        }
        if (text.isNullOrBlank()) {
            Toast.makeText(this, "Не удалось открыть промт", Toast.LENGTH_SHORT).show()
            return
        }
        saveCurrent()
        openChat(store.newChat(p.first, text.take(MAX_TEXT_CHARS)), true)
    }

    private val speech = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { r ->
        if (r.resultCode == RESULT_OK) {
            val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()
            if (!said.isNullOrBlank()) {
                val cur = userInputEt.text.toString()
                userInputEt.setText(if (cur.isBlank()) said else cur + " " + said)
                userInputEt.setSelection(userInputEt.text.length)
            }
        }
    }

    private fun startVoice() {
        val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
            .putExtra(RecognizerIntent.EXTRA_PROMPT, "Говори")
        try {
            speech.launch(i)
        } catch (e: Exception) {
            Toast.makeText(this, "На телефоне нет службы распознавания речи", Toast.LENGTH_LONG).show()
        }
    }

    // ---------- Фото, код, модели ----------

    private val pickImage = registerForActivityResult(
        ActivityResultContracts.GetContent()
    ) { uri ->
        uri?.let { handleImage(it) }
    }

    private fun handleImage(uri: Uri) {
        Toast.makeText(this, "Распознаю текст, это может занять до минуты...", Toast.LENGTH_LONG).show()
        lifecycleScope.launch(Dispatchers.Default) {
            var text: String? = null
            var err: String? = null
            try {
                text = Ocr.recognize(this@MainActivity, uri)
            } catch (e: Exception) {
                Log.e(TAG, "OCR failed", e)
                err = if (e.message == "OCR_OFF") "OCR_OFF" else "Не получилось распознать: " + e.message
            }
            withContext(Dispatchers.Main) {
                if (err == "OCR_OFF") {
                    Toast.makeText(this@MainActivity, "Распознавание фото ещё не включено в этой сборке", Toast.LENGTH_LONG).show()
                } else if (err != null) {
                    Toast.makeText(this@MainActivity, err, Toast.LENGTH_LONG).show()
                } else if (text.isNullOrBlank()) {
                    Toast.makeText(this@MainActivity, "Текст на фото не найден", Toast.LENGTH_LONG).show()
                } else if (userInputEt.isEnabled) {
                    val cur = userInputEt.text.toString()
                    userInputEt.setText(if (cur.isBlank()) text.trim() else cur + "\n" + text.trim())
                    userInputEt.setSelection(userInputEt.text.length)
                } else {
                    Toast.makeText(this@MainActivity, "Дождись конца ответа и повтори", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun lastAssistantText(): String? {
        for (i in messages.indices.reversed()) {
            val m = messages[i]
            val a = ThinkFormat.answerOnly(m.content)
            if (!m.isUser && a.isNotBlank() && !a.startsWith("Калькулятор:")) return a
        }
        return null
    }

    private fun extractCode(text: String): String? {
        val closed = CODE_REGEX.findAll(text).map { it.groupValues[1].trimEnd() }.toList()
        if (closed.isNotEmpty()) return closed.joinToString("\n\n")
        val open = CODE_OPEN_REGEX.find(text)
        return open?.groupValues?.get(1)?.trimEnd()
    }

    private fun saveLastCode() {
        val text = lastAssistantText()
        val code = if (text == null) null else extractCode(text)
        if (code.isNullOrBlank()) {
            Toast.makeText(this, "В последнем ответе нет кода", Toast.LENGTH_SHORT).show()
            return
        }
        val name = "limeai_" + (System.currentTimeMillis() / 1000) + ".py"
        try {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "text/x-python")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            if (uri == null) {
                Toast.makeText(this, "Не удалось создать файл", Toast.LENGTH_LONG).show()
                return
            }
            contentResolver.openOutputStream(uri)?.use { it.write((code + "\n").toByteArray(Charsets.UTF_8)) }
            localReply("Сохранила код в «Загрузки»: " + name + "\nЗапуск в Termux: python ~/storage/downloads/" + name)
        } catch (e: Exception) {
            Log.e(TAG, "Save code failed", e)
            Toast.makeText(this, "Не получилось сохранить: " + e.message, Toast.LENGTH_LONG).show()
        }
    }

    private fun copyLastAnswer() {
        val text = lastAssistantText()
        if (text == null) {
            Toast.makeText(this, "Пока нечего копировать", Toast.LENGTH_SHORT).show()
            return
        }
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Limeai", text))
        Toast.makeText(this, "Скопировано", Toast.LENGTH_SHORT).show()
    }

    private fun showModels() {
        val dir = ensureModelsDirectory()
        val files = (dir.listFiles() ?: emptyArray()).filter { it.name.endsWith(FILE_EXTENSION_GGUF) }.sortedBy { it.name }
        val labels = ArrayList<String>()
        for (f in files) {
            labels.add((if (f.path == modelFile?.path) "● " else "") + f.name + " (" + (f.length() / 1048576) + " МБ)")
        }
        labels.add("+ Добавить файл .gguf")
        val dlg = AlertDialog.Builder(this)
            .setTitle("Модели (долгое нажатие: удалить)")
            .setItems(labels.toTypedArray()) { _, which ->
                if (which < files.size) switchModel(files[which]) else getContent.launch(arrayOf("*/*"))
            }
            .setNegativeButton("Закрыть", null)
            .create()
        dlg.show()
        dlg.listView.setOnItemLongClickListener { _, _, pos, _ ->
            if (pos < files.size) {
                dlg.dismiss()
                confirmDeleteModel(files[pos])
            }
            true
        }
    }

    private fun confirmDeleteModel(file: File) {
        if (file.path == modelFile?.path) {
            Toast.makeText(this, "Эта модель сейчас используется", Toast.LENGTH_SHORT).show()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Удалить модель?")
            .setMessage(file.name)
            .setPositiveButton("Удалить") { _, _ ->
                file.delete()
                Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun switchModel(file: File) {
        if (file.path == modelFile?.path) {
            Toast.makeText(this, "Эта модель уже используется", Toast.LENGTH_SHORT).show()
            return
        }
        saveCurrent()
        busy = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        userInputEt.hint = "Загружаю модель..."
        ggufTv.text = "Загружаю модель..."
        val old = currentChat
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                engine.cleanUp()
                engine.loadModel(file.path)
                prefs().edit().putString(PREF_MODEL, file.path).apply()
                withContext(Dispatchers.Main) {
                    modelFile = file
                    modelTitle = file.name
                    busy = false
                    openChat(store.newChat(old?.sysName ?: "", old?.sysText ?: ""), false)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Switch model failed", e)
                withContext(Dispatchers.Main) {
                    busy = false
                    isModelReady = false
                    userActionFab.setImageResource(R.drawable.outline_folder_open_24)
                    userActionFab.isEnabled = true
                    userInputEt.hint = "Ошибка загрузки. Выбери модель кнопкой справа"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    // ---------- Память (заметки) ----------

    private fun notesFile() = File(filesDir, "memory.txt")

    private fun readNotes(): String {
        return try {
            if (notesFile().exists()) notesFile().readText(Charsets.UTF_8).trim() else ""
        } catch (e: Exception) {
            ""
        }
    }

    private fun appendNote(note: String) {
        try {
            val old = readNotes()
            val all = if (old.isEmpty()) note else old + "\n" + note
            notesFile().writeText(all.takeLast(MAX_NOTES_CHARS), Charsets.UTF_8)
        } catch (e: Exception) {
            Log.e(TAG, "Cannot save note", e)
        }
    }

    private fun historyTail(chat: ChatStore.Chat): String {
        val lines = ArrayList<String>()
        var total = 0
        var i = chat.msgs.size - 1
        while (i >= 0 && total < HISTORY_CHARS) {
            val (u, t) = chat.msgs[i]
            val body = if (u) t else ThinkFormat.answerOnly(t)
            val line = (if (u) "Пользователь: " else "Ассистент: ") + body.take(300).replace("\n", " ")
            lines.add(line)
            total += line.length
            i--
        }
        lines.reverse()
        return lines.joinToString("\n")
    }

    private fun buildSystem(chat: ChatStore.Chat): String {
        val sb = StringBuilder()
        if (chat.sysText.isNotBlank()) sb.append(chat.sysText)
        val notes = readNotes()
        if (notes.isNotBlank()) {
            if (sb.isNotEmpty()) sb.append("\n\n")
            sb.append("ЗАМЕТКИ О ПОЛЬЗОВАТЕЛЕ (он просил это запомнить):\n").append(notes)
        }
        if (Robot.ENABLED) {
            val ms = Robot.macroNames(this)
            if (ms.isNotEmpty()) {
                if (sb.isNotEmpty()) sb.append("\n\n")
                sb.append("ДЕЙСТВИЯ РОБОТА (записаны пользователем). Чтобы выполнить, напиши [[macro: название]]. Можно несколько через точку с запятой, а также: открой <приложение>; закрой <приложение>; домой; назад; подожди N.\nНазвания: ")
                sb.append(ms.joinToString("; "))
            }
        }
        val tail = historyTail(chat)
        if (tail.isNotBlank()) {
            if (sb.isNotEmpty()) sb.append("\n\n")
            sb.append("ПРОШЛАЯ ЧАСТЬ ЭТОГО РАЗГОВОРА (для памяти, не пересказывай её):\n").append(tail)
        }
        return sb.toString()
    }

    // ---------- Чаты ----------

    private fun saveCurrent() {
        val chat = currentChat ?: return
        chat.msgs.clear()
        for (m in messages) {
            if (m.content.isNotBlank()) chat.msgs.add(Pair(m.isUser, m.content))
        }
        if (chat.msgs.isEmpty()) return
        if (chat.title == DEFAULT_TITLE) {
            val first = chat.msgs.firstOrNull { it.first }
            if (first != null) {
                chat.title = first.second.replace("\n", " ").take(30)
                refreshStatus()
            }
        }
        try {
            store.save(chat)
        } catch (e: Exception) {
            Log.e(TAG, "Cannot save chat", e)
        }
    }

    private fun startKeepAlive() {
        try {
            startForegroundService(Intent(this, ModelService::class.java))
        } catch (e: Exception) {
            Log.w(TAG, "Cannot start service", e)
        }
    }

    // ---------- Уроки: обучение подсказками ----------

    private fun lastPair(): Pair<String, String>? {
        var i = messages.size - 1
        while (i >= 0) {
            val m = messages[i]
            if (!m.isUser) {
                val a = ThinkFormat.answerOnly(m.content)
                var j = i - 1
                while (j >= 0 && !messages[j].isUser) j--
                if (a.isNotBlank() && j >= 0) {
                    val q = messages[j].content
                    if (!q.startsWith("/") && !q.startsWith("=")) return Pair(q, a)
                }
            }
            i--
        }
        return null
    }

    private fun withLessons(question: String): String {
        val hits = lessons.relevant(question)
        if (hits.isEmpty()) return question
        Toast.makeText(this, "Использую уроков: " + hits.size, Toast.LENGTH_SHORT).show()
        val sb = StringBuilder("Подсказки из прошлого обучения (если подходят, используй их):\n")
        for (l in hits) {
            sb.append("Вопрос: ").append(l.q).append("\n")
            sb.append(if (l.good) "Хороший ответ: " else "Правильный ответ: ").append(l.a).append("\n\n")
        }
        sb.append("Новый вопрос пользователя: ").append(question)
        return sb.toString()
    }

    // ---------- Робот ----------

    override fun onResume() {
        super.onResume()
        askMacroName()
    }

    private fun showRobotDialog() {
        if (!Robot.ENABLED) {
            AlertDialog.Builder(this)
                .setTitle("Робот")
                .setMessage("В этой сборке робот выключен. Чтобы включить, создай в репозитории GitHub пустой файл macro.flag и дождись новой сборки.")
                .setPositiveButton("Понятно", null)
                .show()
            return
        }
        val items = arrayOf(
            "1. Включить службу доступа",
            "2. Разрешить поверх других окон",
            "3. Показать кнопку AI",
            "Скрыть кнопку AI",
            "Мои действия",
            "Как пользоваться"
        )
        AlertDialog.Builder(this)
            .setTitle("Робот")
            .setItems(items) { _, which ->
                when (which) {
                    0 -> Robot.openAccessibilitySettings(this)
                    1 -> Robot.openOverlaySettings(this)
                    2 -> Toast.makeText(this, Robot.setOverlay(this, true), Toast.LENGTH_LONG).show()
                    3 -> Toast.makeText(this, Robot.setOverlay(this, false), Toast.LENGTH_LONG).show()
                    4 -> showMacros()
                    5 -> showRobotHelp()
                }
            }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun showMacros() {
        val names = Robot.macroNames(this)
        if (names.isEmpty()) {
            Toast.makeText(this, "Записанных действий пока нет", Toast.LENGTH_SHORT).show()
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Мои действия (нажми, чтобы удалить)")
            .setItems(names.toTypedArray()) { _, which ->
                val n = names[which]
                AlertDialog.Builder(this)
                    .setTitle("Удалить действие?")
                    .setMessage(n)
                    .setPositiveButton("Удалить") { _, _ ->
                        Robot.deleteMacro(this, n)
                        Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
                    }
                    .setNegativeButton("Отмена", null)
                    .show()
            }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun showRobotHelp() {
        AlertDialog.Builder(this)
            .setTitle("Как научить ИИ действию")
            .setMessage(
                "1. Пункт 1: включи службу доступа Limeai (Android покажет предупреждение, это нормально).\n" +
                    "2. Пункт 2: разреши показ поверх других окон. На Xiaomi ещё зайди в Настройки, Приложения, Limeai, Другие разрешения и включи всплывающие окна в фоне и автозапуск.\n" +
                    "3. Пункт 3: появится кнопка AI, её можно двигать пальцем.\n" +
                    "4. Открой нужное приложение, нажми AI, затем Научить ИИ, сделай нужные нажатия, снова нажми AI и Стоп записи.\n" +
                    "5. Откроется Limeai: назови действие, например Открой Kinemaster.\n" +
                    "6. Запуск: /выполни Открой Kinemaster; закрой Kinemaster. Или модель сама напишет [[macro: название]] и спросит разрешение.\n\n" +
                    "Записываются только простые нажатия. Прокрутка, перетаскивание, ввод текста и игры не записываются."
            )
            .setPositiveButton("Понятно", null)
            .show()
    }

    private fun askMacroName() {
        if (!Robot.ENABLED || namingShown || !Robot.hasPending(this)) return
        namingShown = true
        val input = EditText(this)
        input.hint = "Например: Открой Kinemaster"
        AlertDialog.Builder(this)
            .setTitle("Как назвать это действие?")
            .setView(input)
            .setCancelable(false)
            .setPositiveButton("Сохранить") { _, _ ->
                namingShown = false
                val name = input.text.toString().trim()
                if (name.isEmpty() || !Robot.savePending(this, name)) {
                    Robot.discardPending(this)
                    Toast.makeText(this, "Название не введено, запись удалена", Toast.LENGTH_LONG).show()
                } else {
                    Toast.makeText(this, "Сохранено. Запуск: /выполни " + name, Toast.LENGTH_LONG).show()
                }
            }
            .setNegativeButton("Удалить запись") { _, _ ->
                namingShown = false
                Robot.discardPending(this)
            }
            .show()
    }

    private fun toggleThink() {
        ThinkFormat.show = !ThinkFormat.show
        prefs().edit().putBoolean("show_think", ThinkFormat.show).apply()
        messageAdapter.notifyDataSetChanged()
        Toast.makeText(this, if (ThinkFormat.show) "Размышления показаны" else "Размышления скрыты", Toast.LENGTH_SHORT).show()
    }

    private fun exitApp() {
        generationJob?.cancel()
        saveCurrent()
        try {
            stopService(Intent(this, ModelService::class.java))
            if (::engine.isInitialized) engine.destroy()
        } catch (e: Exception) {
            Log.w(TAG, "Exit cleanup failed", e)
        }
        finishAffinity()
        Process.killProcess(Process.myPid())
    }

    private fun openChat(chat: ChatStore.Chat, reload: Boolean) {
        val file = modelFile ?: return
        startKeepAlive()
        busy = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        userInputEt.hint = "Готовлю чат..."

        currentChat = chat
        messages.clear()
        for ((u, t) in chat.msgs) {
            messages.add(Message(UUID.randomUUID().toString(), t, u))
        }
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(maxOf(messages.size - 1, 0))
        refreshStatus()
        prefs().edit().putString(PREF_LAST_CHAT, chat.id).apply()

        lifecycleScope.launch(Dispatchers.IO) {
            try {
                if (reload) {
                    engine.cleanUp()
                    engine.loadModel(file.path)
                }
                val sys = buildSystem(chat)
                if (sys.isNotBlank()) {
                    engine.setSystemPrompt(sys)
                }
                withContext(Dispatchers.Main) {
                    userInputEt.hint = "Напиши сообщение"
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                }
            } catch (e: Exception) {
                Log.e(TAG, "Open chat failed", e)
                withContext(Dispatchers.Main) {
                    userInputEt.hint = "Ошибка. Перезапусти приложение"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
                }
            } finally {
                busy = false
            }
        }
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun showChats() {
        saveCurrent()
        val all = store.list()
        if (all.isEmpty()) {
            Toast.makeText(this, "Пока нет сохранённых чатов", Toast.LENGTH_SHORT).show()
            return
        }
        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL
        box.setPadding(dp(20), dp(8), dp(20), 0)
        val search = EditText(this)
        search.hint = "Поиск по чатам"
        search.maxLines = 1
        search.setSingleLine(true)
        val listView = ListView(this)
        val shown = ArrayList<ChatMeta>()
        val adapter = ArrayAdapter<String>(this, android.R.layout.simple_list_item_1, ArrayList<String>())

        fun refill(q: String) {
            val t = q.trim().lowercase()
            shown.clear()
            for (m in all) {
                if (t.isEmpty() || m.title.lowercase().contains(t) || m.text.contains(t)) shown.add(m)
            }
            adapter.clear()
            adapter.addAll(shown.map { it.title })
            adapter.notifyDataSetChanged()
        }
        refill("")
        listView.adapter = adapter
        search.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                refill(s?.toString() ?: "")
            }
            override fun afterTextChanged(s: Editable?) {}
        })
        box.addView(search)
        box.addView(listView, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(360)))

        val dlg = AlertDialog.Builder(this)
            .setTitle("Чаты (долгое нажатие: меню)")
            .setView(box)
            .setNegativeButton("Закрыть", null)
            .create()
        listView.setOnItemClickListener { _, _, pos, _ ->
            dlg.dismiss()
            openSelected(shown[pos].id)
        }
        listView.setOnItemLongClickListener { _, _, pos, _ ->
            dlg.dismiss()
            chatActions(shown[pos])
            true
        }
        dlg.show()
    }

    private fun chatActions(meta: ChatMeta) {
        AlertDialog.Builder(this)
            .setTitle(meta.title)
            .setItems(arrayOf("Переименовать", "Удалить")) { _, which ->
                if (which == 0) renameChat(meta) else confirmDelete(meta)
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun renameChat(meta: ChatMeta) {
        val input = EditText(this)
        input.setText(meta.title)
        input.setSelection(input.text.length)
        AlertDialog.Builder(this)
            .setTitle("Название чата")
            .setView(input)
            .setPositiveButton("Сохранить") { _, _ ->
                val name = input.text.toString().trim().take(40)
                if (name.isNotEmpty()) {
                    if (meta.id == currentChat?.id) {
                        saveCurrent()
                        val c = currentChat
                        if (c != null) {
                            c.title = name
                            try { store.save(c) } catch (e: Exception) { Log.e(TAG, "Rename failed", e) }
                            refreshStatus()
                        }
                    } else {
                        val c = store.load(meta.id)
                        if (c != null) {
                            c.title = name
                            try { store.save(c) } catch (e: Exception) { Log.e(TAG, "Rename failed", e) }
                        }
                    }
                }
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun openSelected(id: String) {
        if (id == currentChat?.id) return
        saveCurrent()
        val chat = store.load(id)
        if (chat == null) {
            Toast.makeText(this, "Не удалось открыть чат", Toast.LENGTH_SHORT).show()
            return
        }
        openChat(chat, true)
    }

    private fun confirmDelete(meta: ChatMeta) {
        AlertDialog.Builder(this)
            .setTitle("Удалить чат?")
            .setMessage(meta.title)
            .setPositiveButton("Удалить") { _, _ ->
                store.delete(meta.id)
                if (meta.id == currentChat?.id) {
                    val c = currentChat
                    currentChat = null
                    openChat(store.newChat(c?.sysName ?: "", c?.sysText ?: ""), true)
                }
                Toast.makeText(this, "Удалено", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun handleSelectedText(uri: Uri) {
        lifecycleScope.launch(Dispatchers.IO) {
            val raw = try {
                contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
            } catch (e: Exception) {
                Log.e(TAG, "Cannot read text file", e)
                null
            }
            withContext(Dispatchers.Main) {
                if (raw.isNullOrBlank()) {
                    Toast.makeText(this@MainActivity, "Не смог прочитать файл или он пустой", Toast.LENGTH_LONG).show()
                } else {
                    val trimmed = raw.trim()
                    val text = if (trimmed.length > MAX_TEXT_CHARS) trimmed.take(MAX_TEXT_CHARS) else trimmed
                    saveCurrent()
                    openChat(store.newChat(displayName(uri), text), true)
                }
            }
        }
    }

    // ---------- Модель ----------

    private suspend fun autoLoadModel() {
        val path = prefs().getString(PREF_MODEL, null) ?: return
        val file = File(path)
        if (!file.exists()) return
        withContext(Dispatchers.Main) {
            userActionFab.isEnabled = false
            userInputEt.hint = "Загружаю модель..."
            ggufTv.text = "Загружаю модель..."
        }
        try {
            val alreadyLoaded = engine.state.value is InferenceEngine.State.ModelReady
            if (!alreadyLoaded) {
                withContext(Dispatchers.IO) { engine.loadModel(file.path) }
            }
            val lastId = prefs().getString(PREF_LAST_CHAT, null)
            val chat = (if (lastId != null) store.load(lastId) else null) ?: store.newChat("", "")
            withContext(Dispatchers.Main) {
                modelFile = file
                modelTitle = file.name
                isModelReady = true
                userActionFab.setImageResource(R.drawable.outline_send_24)
                openChat(chat, alreadyLoaded)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Auto load failed", e)
            withContext(Dispatchers.Main) {
                userActionFab.isEnabled = true
                userInputEt.hint = "Сначала выбери файл модели"
                ggufTv.text = "Выбери файл модели (.gguf) кнопкой внизу справа"
            }
        }
    }

    private fun handleSelectedModel(uri: Uri) {
        busy = true
        userActionFab.isEnabled = false
        userInputEt.isEnabled = false
        userInputEt.hint = "Читаю модель..."
        ggufTv.text = "Читаю файл модели..."

        lifecycleScope.launch(Dispatchers.IO) {
            try {
                Log.i(TAG, "Parsing GGUF metadata...")
                val metadata = contentResolver.openInputStream(uri)?.use {
                    GgufMetadataReader.create().readStructuredMetadata(it)
                } ?: throw IllegalStateException("Не удалось прочитать файл модели")
                val modelName = metadata.filename() + FILE_EXTENSION_GGUF
                val file = contentResolver.openInputStream(uri)?.use { input ->
                    ensureModelFile(modelName, input)
                } ?: throw IllegalStateException("Не удалось скопировать файл модели")
                if (isModelReady) engine.cleanUp()
                loadModel(modelName, file)
                prefs().edit().putString(PREF_MODEL, file.path).apply()

                withContext(Dispatchers.Main) {
                    modelFile = file
                    modelTitle = modelName
                    isModelReady = true
                    busy = false
                    userActionFab.setImageResource(R.drawable.outline_send_24)
                    openChat(store.newChat("", ""), false)
                }
            } catch (e: Exception) {
                Log.e(TAG, "Model load failed", e)
                withContext(Dispatchers.Main) {
                    busy = false
                    isModelReady = false
                    userActionFab.setImageResource(R.drawable.outline_folder_open_24)
                    userActionFab.isEnabled = true
                    userInputEt.hint = "Ошибка загрузки. Выбери модель кнопкой справа"
                    Toast.makeText(this@MainActivity, "Ошибка: " + e.message, Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private suspend fun ensureModelFile(modelName: String, input: InputStream) =
        withContext(Dispatchers.IO) {
            File(ensureModelsDirectory(), modelName).also { file ->
                if (!file.exists()) {
                    Log.i(TAG, "Start copying file to $modelName")
                    withContext(Dispatchers.Main) {
                        userInputEt.hint = "Копирую модель..."
                    }
                    FileOutputStream(file).use { input.copyTo(it) }
                    Log.i(TAG, "Finished copying file to $modelName")
                } else {
                    Log.i(TAG, "File already exists $modelName")
                }
            }
        }

    private suspend fun loadModel(modelName: String, modelFile: File) =
        withContext(Dispatchers.IO) {
            Log.i(TAG, "Loading model $modelName")
            withContext(Dispatchers.Main) {
                userInputEt.hint = "Загружаю модель..."
            }
            engine.loadModel(modelFile.path)
        }

    // ---------- Сообщения ----------

    private fun localReply(text: String) {
        messages.add(Message(UUID.randomUUID().toString(), text, false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)
        saveCurrent()
    }

    private fun handleUserInput() {
        val userMsg = userInputEt.text.toString().trim()
        if (userMsg.isEmpty()) {
            Toast.makeText(this, "Сообщение пустое", Toast.LENGTH_SHORT).show()
            return
        }
        userInputEt.text = null
        messages.add(Message(UUID.randomUUID().toString(), userMsg, true))
        saveCurrent()

        val low = userMsg.lowercase()
        if (userMsg.startsWith("=")) {
            val r = Calc.eval(userMsg.substring(1))
            localReply(if (r != null) "Калькулятор: " + r else "Калькулятор: не понял выражение")
            return
        }
        if (low.startsWith("/запомни")) {
            val note = userMsg.substring("/запомни".length).trim()
            if (note.isEmpty()) {
                localReply("Напиши, что запомнить. Например: /запомни я учусь в 7 классе")
            } else {
                appendNote(note)
                localReply("Запомнила: " + note + "\nЗаметка будет учитываться в новых чатах и при открытии чатов.")
            }
            return
        }
        if (low == "/память") {
            val n = readNotes()
            localReply(if (n.isBlank()) "Память пуста." else "Я помню:\n" + n)
            return
        }
        if (low == "/забудь") {
            notesFile().delete()
            localReply("Стёрла все заметки.")
            return
        }

        if (low.startsWith("/internet")) {
            val q = userMsg.substring("/internet".length).trim()
            if (q.isEmpty()) {
                localReply("Напиши вопрос после команды. Например: /internet сколько живут черепахи")
            } else {
                searchWeb(q)
            }
            return
        }
        if (low.startsWith("/открой")) {
            val a = userMsg.substring("/открой".length).trim()
            localReply(if (a.isEmpty()) "Напиши название приложения. Например: /открой камера" else performAction("open", a))
            return
        }
        if (low.startsWith("/найди")) {
            val a = userMsg.substring("/найди".length).trim()
            localReply(if (a.isEmpty()) "Напиши, что искать. Например: /найди рецепт борща" else performAction("search", a))
            return
        }
        if (low.startsWith("/будильник")) {
            val a = userMsg.substring("/будильник".length).trim()
            localReply(performAction("alarm", a))
            return
        }
        if (low.startsWith("/таймер")) {
            val a = userMsg.substring("/таймер".length).trim()
            localReply(performAction("timer", a))
            return
        }
        if (low == "/хорошо") {
            val p = lastPair()
            if (p == null) {
                localReply("Нечего запоминать: сначала задай вопрос и получи ответ.")
            } else {
                lessons.add(p.first, p.second, true)
                localReply("Урок сохранён: этот ответ хороший. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low.startsWith("/неверно")) {
            val fix = userMsg.substring("/неверно".length).trim()
            val p = lastPair()
            if (fix.isEmpty()) {
                localReply("Напиши правильный ответ после команды. Например: /неверно x = 5")
            } else if (p == null) {
                localReply("Нечего исправлять: сначала задай вопрос.")
            } else {
                lessons.add(p.first, fix, false)
                localReply("Урок сохранён: запомнен правильный ответ. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low.startsWith("/урок") && !low.startsWith("/уроки")) {
            val body = userMsg.substring("/урок".length).trim()
            val eq = body.indexOf("=")
            if (eq <= 0 || eq == body.length - 1) {
                localReply("Формат: /урок вопрос = ответ")
            } else {
                lessons.add(body.substring(0, eq), body.substring(eq + 1), false)
                localReply("Урок сохранён. Всего уроков: " + lessons.count())
            }
            return
        }
        if (low == "/уроки") {
            val l = lessons.last(5)
            localReply(
                if (l.isEmpty()) "Уроков пока нет. Научи командой /неверно или /хорошо."
                else "Всего уроков: " + lessons.count() + "\nПоследние:\n" + l.joinToString("\n") { "- " + it.q.take(60) + " => " + it.a.take(60) }
            )
            return
        }
        if (low == "/забудь уроки") {
            lessons.clear()
            localReply("Все уроки стёрты.")
            return
        }
        if (low.startsWith("/выполни")) {
            val a = userMsg.substring("/выполни".length).trim()
            localReply(
                if (a.isEmpty()) "Напиши, что выполнить. Например: /выполни Открой Kinemaster; закрой Kinemaster"
                else Robot.run(this, a)
            )
            return
        }
        if (low == "/действия") {
            val n = Robot.macroNames(this)
            localReply(if (n.isEmpty()) "Записанных действий пока нет." else "Мои действия:\n" + n.joinToString("\n"))
            return
        }
        if (low == "/робот") {
            showRobotDialog()
            return
        }
        if (low == "/код") {
            saveLastCode()
            return
        }
        if (low == "/копировать") {
            copyLastAnswer()
            return
        }
        if (low == "/помощь") {
            localReply(HELP_TEXT)
            return
        }

        generate(withLessons(userMsg), 0)
    }

    private fun generate(prompt: String, depth: Int) {
        generating = true
        userInputEt.isEnabled = false
        userActionFab.isEnabled = true
        userActionFab.setImageResource(R.drawable.ic_stop)
        lastAssistantMsg.clear()
        messages.add(Message(UUID.randomUUID().toString(), "", false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)

        generationJob = lifecycleScope.launch(Dispatchers.Default) {
            var completed = false
            var tokenCount = 0
            try {
                engine.sendUserPrompt(prompt, 2048).collect { token ->
                    withContext(Dispatchers.Main) {
                        val messageCount = messages.size
                        check(messageCount > 0 && !messages[messageCount - 1].isUser)

                        messages.removeAt(messageCount - 1).copy(
                            content = lastAssistantMsg.append(token).toString()
                        ).let { messages.add(it) }

                        messageAdapter.notifyItemChanged(messages.size - 1)
                        messagesRv.scrollToPosition(messages.size - 1)
                        tokenCount++
                        if (tokenCount % 40 == 0) saveCurrent()
                    }
                }
                completed = true
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.e(TAG, "Generation failed", e)
                withContext(Dispatchers.Main) {
                    setLastMessage("Ошибка генерации: " + (e.message ?: "неизвестная ошибка"))
                }
            } finally {
                withContext(NonCancellable + Dispatchers.Main) {
                    finishGeneration(completed, depth)
                }
            }
        }
    }

    private fun finishGeneration(completed: Boolean, depth: Int) {
        val rawText = lastAssistantMsg.toString()
        if (rawText.contains("<think>") && !rawText.contains("</think>")) {
            setLastMessage(rawText + "</think>")
        }
        val text = ThinkFormat.answerOnly(rawText)
        if (completed && depth < MAX_TOOL_DEPTH) {
            val calls = CALC_REGEX.findAll(text).map { it.groupValues[1].trim() }.toList()
            if (calls.isNotEmpty()) {
                val lines = calls.map { e ->
                    val r = Calc.eval(e)
                    if (r != null) e + " = " + r else e + " = ошибка, проверь запись"
                }
                val joined = lines.joinToString("\n")
                messages.add(Message(UUID.randomUUID().toString(), "Калькулятор:\n" + joined, false))
                messageAdapter.notifyDataSetChanged()
                generate(
                    "Результат калькулятора:\n" + joined +
                        "\nИспользуй именно эти результаты и допиши решение до конца.",
                    depth + 1
                )
                return
            }
        }
        saveCurrent()
        generating = false
        userActionFab.setImageResource(R.drawable.outline_send_24)
        userInputEt.isEnabled = true
        userActionFab.isEnabled = true
        val act = ACTION_REGEX.find(text)
        if (completed && act != null) {
            askAction(act.groupValues[1].lowercase(), act.groupValues[2].trim())
        }
    }

    private fun setLastMessage(text: String) {
        val n = messages.size
        if (n > 0) {
            messages.removeAt(n - 1).copy(content = text).let { messages.add(it) }
            messageAdapter.notifyDataSetChanged()
            messagesRv.scrollToPosition(messages.size - 1)
        }
    }

    private fun searchWeb(q: String) {
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        messages.add(Message(UUID.randomUUID().toString(), "Ищу в интернете (Википедия)...", false))
        messageAdapter.notifyDataSetChanged()
        messagesRv.scrollToPosition(messages.size - 1)

        lifecycleScope.launch(Dispatchers.IO) {
            val result = try {
                WebSearch.wiki(q)
            } catch (e: Exception) {
                Log.e(TAG, "Web search failed", e)
                null
            }
            withContext(Dispatchers.Main) {
                if (result == null) {
                    setLastMessage("Не получилось выйти в интернет: нет связи или сервис не отвечает.")
                    saveCurrent()
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                } else if (result.isEmpty()) {
                    setLastMessage("В Википедии ничего не нашлось по запросу: " + q)
                    saveCurrent()
                    userInputEt.isEnabled = true
                    userActionFab.isEnabled = true
                } else {
                    val sb = StringBuilder()
                    for ((title, extract) in result) {
                        sb.append("Статья «" + title + "»: " + extract + "\n\n")
                    }
                    val data = sb.toString().take(2200)
                    setLastMessage("Нашла в Википедии: " + result.joinToString(", ") { it.first })
                    generate(
                        "Вопрос пользователя: " + q + "\n\nДанные из интернета (Википедия):\n" + data +
                            "\nОтветь на вопрос, используя ТОЛЬКО эти данные. Если ответа в них нет, прямо скажи, что не нашла. В конце напиши: Источник: Википедия.",
                        0
                    )
                }
            }
        }
    }

    private fun findApp(query: String): Pair<String, String>? {
        val pm = packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = pm.queryIntentActivities(intent, 0)
        var q = query.trim().lowercase()
        val aliases = mapOf(
            "хром" to "chrome", "ютуб" to "youtube", "телеграм" to "telegram",
            "телеграмм" to "telegram", "ватсап" to "whatsapp", "вк" to "vk"
        )
        q = aliases[q] ?: q
        var best: Pair<String, String>? = null
        for (ri in apps) {
            val label = ri.loadLabel(pm).toString()
            val l = label.lowercase()
            val pkg = ri.activityInfo.packageName
            if (l == q) return Pair(label, pkg)
            if (best == null && q.isNotEmpty() && (l.contains(q) || (l.length >= 3 && q.contains(l)))) {
                best = Pair(label, pkg)
            }
        }
        return best
    }

    private fun performAction(kind: String, arg: String): String {
        return try {
            when (kind) {
                "open" -> {
                    val app = findApp(arg) ?: return "Не нашла приложение: " + arg
                    val i = packageManager.getLaunchIntentForPackage(app.second)
                        ?: return "Это приложение нельзя открыть: " + app.first
                    startActivity(i)
                    "Открываю: " + app.first
                }
                "url" -> {
                    val u = arg.trim()
                    if (!(u.startsWith("http://") || u.startsWith("https://"))) {
                        return "Разрешены только ссылки, которые начинаются с http или https"
                    }
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u)))
                    "Открываю ссылку"
                }
                "search" -> {
                    val q = arg.trim()
                    if (q.isEmpty()) return "Нечего искать"
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + Uri.encode(q))))
                    "Ищу в браузере: " + q
                }
                "alarm" -> {
                    val m = Regex("(\\d{1,2})[:.](\\d{2})").find(arg)
                        ?: return "Напиши время так: /будильник 07:30"
                    val h = m.groupValues[1].toInt()
                    val min = m.groupValues[2].toInt()
                    if (h > 23 || min > 59) return "Такого времени не бывает"
                    val i = Intent(AlarmClock.ACTION_SET_ALARM)
                        .putExtra(AlarmClock.EXTRA_HOUR, h)
                        .putExtra(AlarmClock.EXTRA_MINUTES, min)
                        .putExtra(AlarmClock.EXTRA_MESSAGE, "Будильник")
                    startActivity(i)
                    "Ставлю будильник на " + m.groupValues[1].padStart(2, '0') + ":" + m.groupValues[2]
                }
                "timer" -> {
                    val mins = arg.trim().toIntOrNull()
                        ?: return "Напиши минуты числом: /таймер 10"
                    if (mins < 1 || mins > 1440) return "Таймер от 1 до 1440 минут"
                    val i = Intent(AlarmClock.ACTION_SET_TIMER)
                        .putExtra(AlarmClock.EXTRA_LENGTH, mins * 60)
                        .putExtra(AlarmClock.EXTRA_MESSAGE, "Таймер")
                    startActivity(i)
                    "Ставлю таймер на " + mins + " мин."
                }
                "macro" -> Robot.run(this, arg)
                else -> "Не знаю такого действия"
            }
        } catch (e: Exception) {
            Log.e(TAG, "Action failed", e)
            "Не получилось: " + e.message
        }
    }

    private fun askAction(kind: String, arg: String) {
        val what = when (kind) {
            "open" -> "Открыть приложение: " + arg
            "url" -> "Открыть ссылку: " + arg
            "search" -> "Найти в браузере: " + arg
            "alarm" -> "Поставить будильник на " + arg
            "timer" -> "Поставить таймер на " + arg + " мин."
            "macro" -> "Выполнить действия робота: " + arg
            else -> return
        }
        AlertDialog.Builder(this)
            .setTitle("Нейросеть просит действие")
            .setMessage(what)
            .setPositiveButton("Разрешить") { _, _ -> localReply(performAction(kind, arg)) }
            .setNegativeButton("Отклонить") { _, _ -> localReply("Действие отклонено.") }
            .show()
    }

    private fun ensureModelsDirectory() =
        File(filesDir, DIRECTORY_MODELS).also {
            if (it.exists() && !it.isDirectory) { it.delete() }
            if (!it.exists()) { it.mkdir() }
        }

    override fun onStop() {
        saveCurrent()
        super.onStop()
    }

    override fun onDestroy() {
        super.onDestroy()
    }

    companion object {
        private val TAG = MainActivity::class.java.simpleName

        private const val DIRECTORY_MODELS = "models"
        private const val FILE_EXTENSION_GGUF = ".gguf"
        private const val MAX_TEXT_CHARS = 4000
        private const val MAX_NOTES_CHARS = 1000
        private const val HISTORY_CHARS = 800
        private const val MAX_TOOL_DEPTH = 3
        private const val PREFS = "llama_prefs"
        private const val PREF_MODEL = "model_path"
        private const val PREF_LAST_CHAT = "last_chat"
        private val CALC_REGEX = Regex("\\[\\[calc:([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private val PROMPTS = listOf(
            Pair("Математика 7 класс", "math7.txt"),
            Pair("Высшая математика", "math_high.txt"),
            Pair("Помощник с руками", "hands.txt"),
            Pair("Программист Python", "python.txt")
        )
        private val CODE_REGEX = Regex("```[a-zA-Z0-9_+-]*\\r?\\n([\\s\\S]*?)```")
        private val CODE_OPEN_REGEX = Regex("```[a-zA-Z0-9_+-]*\\r?\\n([\\s\\S]*)$")
        private val ACTION_REGEX = Regex("\\[\\[(open|url|search|alarm|timer|macro):([^\\]]*)\\]\\]", RegexOption.IGNORE_CASE)
        private const val HELP_TEXT = "Команды:\n" +
            "= 2+2*3  точный калькулятор\n" +
            "/internet вопрос  поиск в Википедии\n" +
            "/открой камера  открыть приложение\n" +
            "/найди рецепт борща  поиск в браузере\n" +
            "/будильник 07:30\n" +
            "/таймер 10  (минуты)\n" +
            "/запомни текст, /память, /забудь  заметки обо мне\n" +
            "/код  сохранить код из ответа в файл .py\n" +
            "/копировать  скопировать последний ответ\n" +
            "/хорошо  запомнить последний ответ как хороший\n" +
            "/неверно правильный ответ  научить на ошибке\n" +
            "/урок вопрос = ответ, /уроки, /забудь уроки\n" +
            "/выполни Открой X; закрой X  действия робота\n" +
            "/действия, /робот\n" +
            "Кнопки: Чаты, плюс (новый чат), скрепка (промты, фото, код, модели), микрофон (голос), квадрат (стоп)"
    }
}

fun GgufMetadata.filename() = when {
    basic.name != null -> {
        basic.name?.let { name ->
            basic.sizeLabel?.let { size ->
                "$name-$size"
            } ?: name
        }
    }
    architecture?.architecture != null -> {
        architecture?.architecture?.let { arch ->
            basic.uuid?.let { uuid ->
                "$arch-$uuid"
            } ?: "$arch-${System.currentTimeMillis()}"
        }
    }
    else -> {
        "model-${System.currentTimeMillis().toHexString()}"
    }
}
'''

LESSONS = r'''package com.example.llama

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class Lesson(val q: String, val a: String, val good: Boolean)

/** Память «уроков»: пары вопрос и правильный ответ. Веса модели не меняются, уроки подставляются в подсказку. */
class LessonStore(private val file: File) {

    private val items = ArrayList<Lesson>()

    init {
        load()
    }

    private fun load() {
        items.clear()
        try {
            if (!file.exists()) return
            val arr = JSONArray(file.readText(Charsets.UTF_8))
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                items.add(Lesson(o.optString("q"), o.optString("a"), o.optBoolean("good", false)))
            }
        } catch (e: Exception) {
            items.clear()
        }
    }

    private fun save() {
        val arr = JSONArray()
        for (l in items) {
            val o = JSONObject()
            o.put("q", l.q)
            o.put("a", l.a)
            o.put("good", l.good)
            arr.put(o)
        }
        file.writeText(arr.toString(), Charsets.UTF_8)
    }

    fun add(q: String, a: String, good: Boolean) {
        items.add(Lesson(q.trim().take(400), a.trim().take(600), good))
        while (items.size > 300) items.removeAt(0)
        save()
    }

    fun count(): Int = items.size

    fun clear() {
        items.clear()
        save()
    }

    fun last(n: Int): List<Lesson> = items.takeLast(n)

    private fun words(s: String): Set<String> {
        val out = HashSet<String>()
        for (w in s.lowercase().split(Regex("[^\\p{L}\\p{N}]+"))) {
            if (w.length >= 4) out.add(w.take(5))
        }
        return out
    }

    fun relevant(question: String, max: Int = 3): List<Lesson> {
        val qw = words(question)
        if (qw.isEmpty()) return emptyList()
        val scored = ArrayList<Pair<Int, Lesson>>()
        for (l in items) {
            val lw = words(l.q)
            var score = 0
            for (w in qw) {
                if (w in lw) score++
            }
            if (score >= 2 || (score >= 1 && qw.size <= 3)) scored.add(Pair(score, l))
        }
        scored.sortByDescending { it.first }
        return scored.take(max).map { it.second }
    }
}
'''

RSCRIPT = r'''package com.example.llama

object RobotScript {
    /** Делит запись вида «Открой Kinemaster; закрой Kinemaster» на отдельные шаги. */
    fun split(text: String): List<String> {
        return text
            .replace("(", "")
            .replace(")", "")
            .split(';', ',', '\n')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
    }
}
'''

MSTORE = r'''package com.example.llama

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class MacroStep(
    val pkg: String,
    val id: String,
    val text: String,
    val desc: String,
    val x: Int,
    val y: Int,
    val gap: Long
)

data class Macro(val name: String, val pkg: String, val steps: List<MacroStep>)

/** Хранит записанные действия робота в личной папке приложения. */
class MacroStore(private val dir: File) {

    init {
        if (!dir.exists()) dir.mkdirs()
    }

    private fun safeName(n: String): String {
        val s = n.lowercase().trim().replace(Regex("[^\\p{L}\\p{N}]+"), "_").trim('_')
        return if (s.isEmpty()) "macro" else s.take(60)
    }

    private fun fileFor(name: String) = File(dir, safeName(name) + ".json")

    private fun pendingFile() = File(dir, "_pending.json")

    private fun toJson(name: String, pkg: String, steps: List<MacroStep>): JSONObject {
        val o = JSONObject()
        o.put("name", name)
        o.put("pkg", pkg)
        val arr = JSONArray()
        for (s in steps) {
            val j = JSONObject()
            j.put("pkg", s.pkg)
            j.put("id", s.id)
            j.put("text", s.text)
            j.put("desc", s.desc)
            j.put("x", s.x)
            j.put("y", s.y)
            j.put("gap", s.gap)
            arr.put(j)
        }
        o.put("steps", arr)
        return o
    }

    private fun fromFile(f: File): Macro? {
        return try {
            val o = JSONObject(f.readText(Charsets.UTF_8))
            val arr = o.optJSONArray("steps") ?: JSONArray()
            val steps = ArrayList<MacroStep>()
            for (i in 0 until arr.length()) {
                val j = arr.getJSONObject(i)
                steps.add(
                    MacroStep(
                        j.optString("pkg"), j.optString("id"), j.optString("text"), j.optString("desc"),
                        j.optInt("x"), j.optInt("y"), j.optLong("gap", 1000L)
                    )
                )
            }
            Macro(o.optString("name"), o.optString("pkg"), steps)
        } catch (e: Exception) {
            null
        }
    }

    fun savePending(pkg: String, steps: List<MacroStep>) {
        pendingFile().writeText(toJson("", pkg, steps).toString(), Charsets.UTF_8)
    }

    fun hasPending(): Boolean = pendingFile().exists()

    fun discardPending() {
        pendingFile().delete()
    }

    fun commitPending(name: String): Boolean {
        val clean = name.trim()
        if (clean.isEmpty()) return false
        val p = fromFile(pendingFile()) ?: return false
        fileFor(clean).writeText(toJson(clean, p.pkg, p.steps).toString(), Charsets.UTF_8)
        pendingFile().delete()
        return true
    }

    private fun all(): List<Macro> {
        val files = dir.listFiles() ?: return emptyList()
        val out = ArrayList<Macro>()
        for (f in files) {
            if (!f.name.endsWith(".json") || f.name == "_pending.json") continue
            val m = fromFile(f)
            if (m != null && m.name.isNotEmpty()) out.add(m)
        }
        out.sortBy { it.name.lowercase() }
        return out
    }

    fun names(): List<String> = all().map { it.name }

    fun findExact(query: String): Macro? {
        val q = query.trim().lowercase()
        return all().firstOrNull { it.name.lowercase() == q }
    }

    fun findFuzzy(query: String): Macro? {
        val q = query.trim().lowercase()
        if (q.isEmpty()) return null
        return all().firstOrNull { val n = it.name.lowercase(); n.contains(q) || q.contains(n) }
    }

    fun delete(name: String): Boolean {
        val m = findExact(name) ?: return false
        return fileFor(m.name).delete()
    }
}
'''

ROBOT_ON = r'''package com.example.llama

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import java.io.File

object Robot {
    const val ENABLED = true

    private fun store(ctx: Context) = MacroStore(File(ctx.filesDir, "macros"))

    fun isServiceOn(ctx: Context): Boolean = LimeRobotService.instance != null

    fun openAccessibilitySettings(ctx: Context) {
        ctx.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun openOverlaySettings(ctx: Context) {
        ctx.startActivity(
            Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:" + ctx.packageName))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        )
    }

    fun setOverlay(ctx: Context, on: Boolean): String {
        val s = LimeRobotService.instance
            ?: return "Служба доступа не включена. Сначала пункт «1. Включить службу доступа»."
        s.setOverlayVisible(on)
        return if (on) "Кнопка AI показана поверх экрана" else "Кнопка AI скрыта"
    }

    fun run(ctx: Context, script: String): String {
        val s = LimeRobotService.instance
            ?: return "Служба доступа не включена. Меню скрепки, пункт Робот, шаг 1."
        return s.runScript(script)
    }

    fun macroNames(ctx: Context): List<String> = store(ctx).names()

    fun deleteMacro(ctx: Context, name: String): Boolean = store(ctx).delete(name)

    fun hasPending(ctx: Context): Boolean = store(ctx).hasPending()

    fun savePending(ctx: Context, name: String): Boolean = store(ctx).commitPending(name)

    fun discardPending(ctx: Context) {
        store(ctx).discardPending()
    }

    fun findPackage(ctx: Context, query: String): Pair<String, String>? {
        val pm = ctx.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = pm.queryIntentActivities(intent, 0)
        var q = query.trim().lowercase()
        val aliases = mapOf(
            "хром" to "chrome", "ютуб" to "youtube", "телеграм" to "telegram",
            "телеграмм" to "telegram", "ватсап" to "whatsapp", "вк" to "vk"
        )
        q = aliases[q] ?: q
        var best: Pair<String, String>? = null
        for (ri in apps) {
            val label = ri.loadLabel(pm).toString()
            val l = label.lowercase()
            val pkg = ri.activityInfo.packageName
            if (l == q) return Pair(label, pkg)
            if (best == null && q.isNotEmpty() && (l.contains(q) || (l.length >= 3 && q.contains(l)))) {
                best = Pair(label, pkg)
            }
        }
        return best
    }
}
'''

ROBOT_OFF = r'''package com.example.llama

import android.content.Context

object Robot {
    const val ENABLED = false

    private const val OFF = "Робот не включён в этой сборке (нужен файл macro.flag в репозитории)."

    fun isServiceOn(ctx: Context): Boolean = false
    fun openAccessibilitySettings(ctx: Context) {}
    fun openOverlaySettings(ctx: Context) {}
    fun setOverlay(ctx: Context, on: Boolean): String = OFF
    fun run(ctx: Context, script: String): String = OFF
    fun macroNames(ctx: Context): List<String> = emptyList()
    fun deleteMacro(ctx: Context, name: String): Boolean = false
    fun hasPending(ctx: Context): Boolean = false
    fun savePending(ctx: Context, name: String): Boolean = false
    fun discardPending(ctx: Context) {}
    fun findPackage(ctx: Context, query: String): Pair<String, String>? = null
}
'''

SERVICE_R = r'''package com.example.llama

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.abs

/**
 * Служба «Робот»: запоминает нажатия, пока включена запись, и повторяет их по команде.
 * Пока запись не включена, служба ничего не читает с экрана.
 */
class LimeRobotService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: LimeRobotService? = null
    }

    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private var wm: WindowManager? = null
    private var rootBox: LinearLayout? = null
    private var panel: LinearLayout? = null
    private var recBtn: Button? = null
    private var stopRunBtn: Button? = null
    private var bubble: TextView? = null

    @Volatile
    private var recording = false

    @Volatile
    private var running = false

    @Volatile
    private var cancelRun = false

    private var steps = ArrayList<MacroStep>()
    private var recStartPkg = ""
    private var lastEventTime = 0L

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        if (getSharedPreferences("robot", Context.MODE_PRIVATE).getBoolean("overlay", false)) {
            showOverlay()
        }
    }

    override fun onUnbind(intent: Intent?): Boolean {
        instance = null
        removeOverlay()
        return super.onUnbind(intent)
    }

    override fun onInterrupt() {}

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (!recording || event == null) return
        if (event.eventType != AccessibilityEvent.TYPE_VIEW_CLICKED) return
        val pkg = event.packageName?.toString() ?: return
        if (pkg == packageName) return
        val src = event.source ?: return
        try {
            val r = Rect()
            src.getBoundsInScreen(r)
            val now = System.currentTimeMillis()
            val gap = if (lastEventTime == 0L) 1000L else (now - lastEventTime).coerceIn(600L, 3000L)
            lastEventTime = now
            val pass = src.isPassword
            val text = if (pass) "" else (src.text?.toString() ?: "").take(80)
            val desc = (src.contentDescription?.toString() ?: "").take(80)
            steps.add(MacroStep(pkg, src.viewIdResourceName ?: "", text, desc, r.centerX(), r.centerY(), gap))
        } finally {
            src.recycle()
        }
    }

    // ---------- Кнопка поверх экрана ----------

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun toast(msg: String) {
        main.post { Toast.makeText(applicationContext, msg, Toast.LENGTH_LONG).show() }
    }

    fun setOverlayVisible(on: Boolean) {
        getSharedPreferences("robot", Context.MODE_PRIVATE).edit().putBoolean("overlay", on).apply()
        main.post { if (on) showOverlay() else removeOverlay() }
    }

    private fun showOverlay() {
        if (rootBox != null) return
        val manager = wm ?: return

        val box = LinearLayout(this)
        box.orientation = LinearLayout.VERTICAL

        val b = TextView(this)
        b.text = "AI"
        b.setTextColor(Color.WHITE)
        b.textSize = 16f
        b.gravity = Gravity.CENTER
        val circle = GradientDrawable()
        circle.shape = GradientDrawable.OVAL
        circle.setColor(Color.parseColor("#6FA314"))
        b.background = circle
        box.addView(b, LinearLayout.LayoutParams(dp(52), dp(52)))

        val p = LinearLayout(this)
        p.orientation = LinearLayout.VERTICAL
        p.setPadding(dp(8), dp(8), dp(8), dp(8))
        val bg = GradientDrawable()
        bg.cornerRadius = dp(14).toFloat()
        bg.setColor(Color.parseColor("#E61F1E1D"))
        p.background = bg
        p.visibility = View.GONE

        val rec = Button(this)
        rec.text = "Научить ИИ"
        rec.setOnClickListener { toggleRecording() }
        p.addView(rec)

        val stopRun = Button(this)
        stopRun.text = "Остановить действие"
        stopRun.setOnClickListener {
            cancelRun = true
            panel?.visibility = View.GONE
        }
        p.addView(stopRun)

        val hide = Button(this)
        hide.text = "Скрыть кнопку"
        hide.setOnClickListener { setOverlayVisible(false) }
        p.addView(hide)

        box.addView(p)

        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT
        )
        lp.gravity = Gravity.TOP or Gravity.START
        lp.x = dp(8)
        lp.y = dp(220)

        var downX = 0f
        var downY = 0f
        var startX = 0
        var startY = 0
        var moved = false
        b.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> {
                    downX = e.rawX
                    downY = e.rawY
                    startX = lp.x
                    startY = lp.y
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (e.rawX - downX).toInt()
                    val dy = (e.rawY - downY).toInt()
                    if (abs(dx) > dp(6) || abs(dy) > dp(6)) moved = true
                    if (moved) {
                        lp.x = startX + dx
                        lp.y = startY + dy
                        manager.updateViewLayout(box, lp)
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!moved) {
                        panel?.visibility = if (panel?.visibility == View.VISIBLE) View.GONE else View.VISIBLE
                    }
                    true
                }
                else -> false
            }
        }

        rootBox = box
        panel = p
        recBtn = rec
        stopRunBtn = stopRun
        bubble = b
        manager.addView(box, lp)
        refreshButtons()
    }

    private fun removeOverlay() {
        val box = rootBox ?: return
        try {
            wm?.removeView(box)
        } catch (e: Exception) {
            // окно уже убрано
        }
        rootBox = null
        panel = null
        recBtn = null
        stopRunBtn = null
        bubble = null
    }

    private fun refreshButtons() {
        main.post {
            recBtn?.text = if (recording) "Стоп записи" else "Научить ИИ"
            val d = bubble?.background as? GradientDrawable
            d?.setColor(Color.parseColor(if (recording) "#D32F2F" else "#6FA314"))
            bubble?.text = if (recording) "REC" else "AI"
        }
    }

    // ---------- Запись ----------

    private fun toggleRecording() {
        if (recording) stopRecording() else startRecording()
    }

    private fun startRecording() {
        if (running) {
            toast("Сейчас выполняется действие")
            return
        }
        steps = ArrayList()
        lastEventTime = 0L
        val cur = rootInActiveWindow?.packageName?.toString() ?: ""
        recStartPkg = if (cur == packageName) "" else cur
        recording = true
        refreshButtons()
        panel?.visibility = View.GONE
        toast("Запись идёт. Нажимай нужные кнопки, потом нажми AI и «Стоп записи».")
    }

    private fun stopRecording() {
        recording = false
        refreshButtons()
        panel?.visibility = View.GONE
        if (steps.isEmpty()) {
            toast("Ничего не записано. Нажми кнопки на экране между стартом и стопом.")
            return
        }
        MacroStore(File(filesDir, "macros")).savePending(recStartPkg, steps)
        try {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            )
        } catch (e: Exception) {
            toast("Запись сохранена. Открой Limeai, чтобы дать ей название.")
        }
    }

    // ---------- Выполнение ----------

    fun runScript(script: String): String {
        val parts = RobotScript.split(script)
        if (parts.isEmpty()) return "Нечего выполнять"
        if (running) return "Уже выполняется другое действие"
        if (recording) return "Сначала закончи запись"
        running = true
        cancelRun = false
        main.post { panel?.visibility = View.GONE }
        worker.execute {
            var msg = "Готово"
            try {
                for (p in parts) {
                    if (cancelRun) {
                        msg = "Остановлено"
                        break
                    }
                    if (!runPart(p)) {
                        msg = "Не знаю действия: " + p
                        break
                    }
                }
            } catch (e: Exception) {
                msg = "Ошибка: " + e.message
            }
            running = false
            toast(msg)
        }
        return "Запускаю: " + parts.joinToString(" → ")
    }

    private fun runPart(p: String): Boolean {
        val store = MacroStore(File(filesDir, "macros"))
        val low = p.lowercase()
        val exact = store.findExact(p)
        if (exact != null) {
            playMacro(exact)
            return true
        }
        when {
            low.startsWith("открой ") -> {
                openApp(p.substring(7).trim())
                Thread.sleep(2500)
                return true
            }
            low.startsWith("закрой ") -> {
                closeApp(p.substring(7).trim())
                return true
            }
            low == "домой" -> {
                performGlobalAction(GLOBAL_ACTION_HOME)
                Thread.sleep(800)
                return true
            }
            low == "назад" -> {
                performGlobalAction(GLOBAL_ACTION_BACK)
                Thread.sleep(800)
                return true
            }
            low == "недавние" -> {
                performGlobalAction(GLOBAL_ACTION_RECENTS)
                Thread.sleep(800)
                return true
            }
            low.startsWith("подожди") -> {
                val n = Regex("\\d+").find(low)?.value?.toIntOrNull() ?: 1
                Thread.sleep(n.coerceIn(1, 60) * 1000L)
                return true
            }
        }
        val fuzzy = store.findFuzzy(p)
        if (fuzzy != null) {
            playMacro(fuzzy)
            return true
        }
        return false
    }

    private fun launchPackage(pkg: String): Boolean {
        val i = packageManager.getLaunchIntentForPackage(pkg) ?: return false
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        main.post {
            try {
                startActivity(i)
            } catch (e: Exception) {
                toast("Не смог открыть приложение")
            }
        }
        return true
    }

    private fun openApp(name: String) {
        val app = Robot.findPackage(this, name)
        if (app == null) {
            toast("Не нашёл приложение: " + name)
            return
        }
        launchPackage(app.second)
    }

    private fun closeApp(name: String) {
        val app = Robot.findPackage(this, name) ?: return
        performGlobalAction(GLOBAL_ACTION_HOME)
        Thread.sleep(700)
        try {
            (getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).killBackgroundProcesses(app.second)
        } catch (e: Exception) {
            // не удалось закрыть
        }
    }

    private fun playMacro(m: Macro) {
        if (m.pkg.isNotEmpty() && launchPackage(m.pkg)) {
            Thread.sleep(2500)
        }
        for (s in m.steps) {
            if (cancelRun) return
            Thread.sleep(s.gap)
            clickStep(s)
        }
    }

    private fun clickStep(s: MacroStep) {
        var done = false
        val rootNode = rootInActiveWindow
        if (rootNode != null) {
            var nodes: List<AccessibilityNodeInfo> = emptyList()
            if (s.id.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByViewId(s.id) ?: emptyList()
            if (nodes.isEmpty() && s.text.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByText(s.text) ?: emptyList()
            if (nodes.isEmpty() && s.desc.isNotEmpty()) nodes = rootNode.findAccessibilityNodeInfosByText(s.desc) ?: emptyList()
            var best: AccessibilityNodeInfo? = null
            var bestD = Int.MAX_VALUE
            val r = Rect()
            for (n in nodes) {
                n.getBoundsInScreen(r)
                val d = abs(r.centerX() - s.x) + abs(r.centerY() - s.y)
                if (d < bestD) {
                    bestD = d
                    best = n
                }
            }
            var cur: AccessibilityNodeInfo? = best
            while (cur != null && !cur.isClickable) cur = cur.parent
            if (cur != null && cur.performAction(AccessibilityNodeInfo.ACTION_CLICK)) done = true
        }
        if (!done) tapAt(s.x, s.y)
    }

    private fun tapAt(x: Int, y: Int) {
        val path = Path()
        path.moveTo(x.toFloat(), y.toFloat())
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, 60))
            .build()
        val latch = CountDownLatch(1)
        dispatchGesture(gesture, object : AccessibilityService.GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) {
                latch.countDown()
            }

            override fun onCancelled(gestureDescription: GestureDescription?) {
                latch.countDown()
            }
        }, null)
        latch.await(2, TimeUnit.SECONDS)
    }
}
'''

A11Y = r'''<?xml version="1.0" encoding="utf-8"?>
<accessibility-service xmlns:android="http://schemas.android.com/apk/res/android"
    android:accessibilityEventTypes="typeViewClicked|typeWindowStateChanged"
    android:accessibilityFeedbackType="feedbackGeneric"
    android:accessibilityFlags="flagDefault|flagReportViewIds|flagIncludeNotImportantViews"
    android:canPerformGestures="true"
    android:canRetrieveWindowContent="true"
    android:description="@string/a11y_desc"
    android:notificationTimeout="100" />
'''

STRINGS3 = r'''<resources>
    <string name="app_name">Limeai</string>
    <string name="a11y_desc">Робот Limeai повторяет нажатия, которые ты сам записал для него, и открывает приложения по твоей команде. Во время записи он запоминает только названия нажатых кнопок. Записанное хранится только на этом телефоне.</string>
</resources>
'''

macro_on = pathlib.Path("macro.flag").exists()

w(kt / "MainActivity.kt", MAIN7)
w(kt / "LessonStore.kt", LESSONS)
w(kt / "RobotScript.kt", RSCRIPT)
w(kt / "MacroStore.kt", MSTORE)
w(kt / "Robot.kt", ROBOT_ON if macro_on else ROBOT_OFF)
w(res / "values/strings.xml", STRINGS3)

if macro_on:
    w(kt / "LimeRobotService.kt", SERVICE_R)
    (res / "xml").mkdir(parents=True, exist_ok=True)
    w(res / "xml/accessibility_config.xml", A11Y)
    _m3 = mf.read_text(encoding="utf-8")
    if "LimeRobotService" not in _m3:
        _anchor = '    <uses-permission android:name="android.permission.INTERNET" />\n'
        assert _anchor in _m3
        _m3 = _m3.replace(
            _anchor,
            _anchor
            + '    <uses-permission android:name="android.permission.SYSTEM_ALERT_WINDOW" />\n'
            + '    <uses-permission android:name="android.permission.KILL_BACKGROUND_PROCESSES" />\n',
        )
        _svc = (
            '        <service\n'
            '            android:name=".LimeRobotService"\n'
            '            android:exported="true"\n'
            '            android:label="Limeai Робот"\n'
            '            android:permission="android.permission.BIND_ACCESSIBILITY_SERVICE">\n'
            '            <intent-filter>\n'
            '                <action android:name="android.accessibilityservice.AccessibilityService" />\n'
            '            </intent-filter>\n'
            '            <meta-data\n'
            '                android:name="android.accessibilityservice"\n'
            '                android:resource="@xml/accessibility_config" />\n'
            '        </service>\n'
        )
        assert _m3.count("    </application>") == 1
        _m3 = _m3.replace("    </application>", _svc + "    </application>")
        mf.write_text(_m3, encoding="utf-8")
    print("Robot ENABLED (macro.flag)")
else:
    print("Robot disabled (no macro.flag)")
print("Patch 3 applied: lessons + robot")
