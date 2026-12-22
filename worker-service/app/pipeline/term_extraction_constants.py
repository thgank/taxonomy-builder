from __future__ import annotations

import re


# Without part-of-speech tags these words, the triggers of relation patterns among them, end a phrase.
STOP_EN = set(
    "the a an is are was were be been being have has had do does did will would shall "
    "should may might can could of in to for on with at by from as into about between "
    "through during before after above below and or but not no nor so if then that this "
    "these those it its he she they we you i my your his her our their me him us them "
    "including includes include especially particularly notably namely like example instance "
    "there here when where while which who whom whose what how why because since until although though however "
    "also than only just even very too both one two three four five via per within without among across against "
    "use uses used using make makes made become becomes became".split()
)

STOP_RU = set(
    "и в не на с что как по это он она они мы вы я а но за то все его её их этот эта "
    "эти из к у так уже от при бы до который когда только или тоже ещё более о об во со для без под над между "
    "через после перед около среди если чтобы где куда поэтому однако также есть был была было были быть будет "
    "может могут является являются являлся являлась относится включая особенно например частности числе именно "
    "которая которое которые которых которого которой которым которому себя себе один одна одно одним из-за".split()
)

STOP_KK = set(
    "және мен бұл сол үшін бойынша сияқты өте бар жоқ емес болып туралы қажет негізгі "
    "арқылы бірге дейін кейін немесе әрі тағы бірақ да де "
    "секілді тәрізді ішінде соның атап айтқанда табылады саналады жатады бен пен ол олар оның олардың осы мына "
    "әрі ал егер себебі өйткені сондай сондықтан сонымен қатар ретінде кезде кезінде үшін деп еді екен болды болады "
    "болған бола болса болатын етеді етті еткен деген дегеніміз бір екі үш төрт бес алты жеті сегіз тоғыз он жүз атты "
    "біз сіз сен біздің сіздің оны оған одан онда онымен оларды оларға оларда мұны мұнда мұндай мұның осында осындай "
    "сонда қай қандай қалай қашан қайда кім кез ғана ең тек яғни та те ғой әсіресе кейде тән аса астам жуық қарай "
    "негізінен әдетте шамамен үнемі алайда дегенмен көбінесе тіпті жиі сирек әрдайым бірден содан сосын сөйтіп мынадай "
    "біртіндеп едәуір бүкіл көп аз бірнеше бірқатар кей сайын рет соң бойы бұрын бастап қарсы тыс өзара тікелей кеңінен "
    "байланысты қарағанда салдарынан әсерінен нәтижесінде барысында арқасында көмегімен тарапынан жағынан орнына "
    "арасында арасындағы құрамында түрде түрінде болуы болуына алып етіп беретін керек қажетті ие".split()
)

STOPWORDS = STOP_EN | STOP_RU | STOP_KK
TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)

# Leading modifiers that say nothing about the class of a thing ("various large models" is just
# "model"). Matched by lemma.
WEAK_MODIFIERS = frozenset(
    """
    other such many much several various certain some different same own few more most less least every each any all
    prior future
    both another first second third fourth last next previous following recent new old good bad well big large small
    great main major minor important significant common general specific particular similar possible available
    additional further early late current present modern total whole entire single multiple numerous typical usual
    overall respective corresponding relevant related known given wide broad narrow long short high low full real true
    false able likely due key popular famous notable prominent simple complex special separate individual actual
    potential original final initial above aforementioned so-called
    крайний четвёртый пятый шестой седьмой восьмой девятый десятый другой такой многий некоторый различный разный новый старый хороший плохой большой крупный небольшой маленький
    малый главный основной важный значительный общий частный данный этот тот первый второй третий последний следующий
    многие
    предыдущий современный нынешний известный подобный похожий возможный определенный определённый отдельный
    собственный сам самый весь каждый любой целый полный высокий низкий длинный короткий широкий узкий простой
    сложный ранний поздний текущий многочисленный единственный необходимый популярный наиболее
    басқа барлық әрбір кейбір көптеген түрлі әртүрлі жаңа ескі жақсы үлкен кіші негізгі маңызды жалпы бірінші екінші
    соңғы келесі алдыңғы қазіргі белгілі ұқсас мүмкін жеке өз өзі әр жоғары төмен ежелгі алғашқы қарапайым ірі
    """.split()
)
# Those of them that may still belong to a fixed name: "large language model", "low Earth orbit".
NAMING_MODIFIERS = frozenset(
    "large small high low long short general common multiple next full real "
    "большой крупный малый высокий низкий общий".split()
)
# "a type of X", "разновидность X", "X түрі": these nouns introduce a class, they are not one.
RELATION_NOUNS = frozenset(
    """
    type kind form class sort variety category subclass subset subtype branch subfield genre species specie example
    style family
    вид тип форма класс разновидность категория раздел подраздел подкласс подвид жанр род сорт пример представитель
    отрасль
    түр түрі түрлері нысаны санаты мысал мысалы
    """.split()
)
# Nouns that are too light to be a concept alone ("part", "year", "section"). They stay allowed
# inside longer terms: "time series", "case law".
LIGHT_NOUNS = RELATION_NOUNS | frozenset(
    """
    one eq num thing item object entity other way lot number amount quantity part piece majority minority rest total range series pair
    group set case fact reason purpose aspect sense matter kind time year month week day hour minute second century
    decade period moment date today tomorrow yesterday end start beginning middle order addition result effect role
    ago bc bce
    place point side level degree extent use name term people person man woman someone everyone figure fig table
    section paper appendix chapter page list note et al ie eg vol pp percent exception effort element difference
    similarity detail contrast attempt need ability possibility lack presence absence existence basis focus emphasis
    advantage disadvantage importance consideration majority combination dozen hundred thousand million
    billion trillion kg km mm cm hz january february march april may june july august september october november
    december monday tuesday wednesday thursday friday saturday sunday
    раз км см мм мкм кг мг млн млрд трлн сутки вещь предмет объект способ число количество часть доля большинство меньшинство ряд пара группа набор случай факт
    причина цель аспект смысл время год месяц неделя день час минута секунда век десятилетие период момент дата
    сегодня конец начало середина порядок результат роль место точка сторона уровень степень использование название
    имя термин человек люди мужчина женщина рисунок рис таблица глава страница список процент тысяча миллион миллиард
    январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь
    зат нәрсе саны бөлігі бөлік рет жағдай себеп мақсат уақыт жыл жылы ай күн күні сағат ғасыр кезең кезінде басы соңы
    алу беру ету болу шығару жасау қою келу кету бөлу бас нәтиже рөлі орын орны деңгей деңгейі атауы адам адамдар кесте сурет бет тізім пайыз мың миллион миллиард
    """.split()
)
