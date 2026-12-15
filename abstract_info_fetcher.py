# класс только качает файлы
import asyncio
import json
import mimetypes
import os.path
import re
import time
from os import makedirs
from zipfile import ZipFile, ZIP_DEFLATED

import requests
from bs4 import BeautifulSoup
from rich.progress import Progress, TaskID

import fucked_up_security
import util


def clone_and_update_header(header: dict, update_data: dict):
    copy = header.copy()
    copy.update(update_data)
    return copy


def get_auth_cookie():
    if os.path.exists("browser_state.json"):
        with open("browser_state.json", "r") as f:
            try:
                cookies_ = json.load(f)['cookies']
                return cookies_
            except Exception:
                return None
    return None


auth_cookie: list = get_auth_cookie()
download_try_limit = 3


class AbstractInfoFetcher:

    def __init__(self, base_url, search_url, name):
        self.__base_url = base_url
        self.__search_url = search_url
        self.__name = name
        pass

    def find_anime(self, title_name: str) -> dict:
        pass

    @property
    def name(self):
        return self.__name

    @property
    def base_url(self):
        return self.__base_url

    @property
    def search_url(self):
        return self.__search_url

    def get_download_links(self, title_url: str):
        pass

    def get_download_header(self, download_url: str) -> dict:
        pass

    def get_download_session(self):
        pass

    def get_download_response_and_file_ext(self, session: requests.Session, download_url: str) -> \
            tuple[
                requests.Response, str]:
        pass

    def download(self, session: requests.Session, download_url: str | (str, list[str]), output_filename: str,
                 progress_bar: Progress,
                 try_count=0, task: TaskID = None) -> bool:
        if try_count >= download_try_limit:
            return False
        try:
            response, ext = self.get_download_response_and_file_ext(session=session, download_url=download_url)
            if ext is None and 'Content-Type' in response.headers:
                ext = mimetypes.guess_extension(response.headers.get('Content-Type'))

            file_len = int(response.headers["Content-Length"])
            if try_count == 0:
                progress_bar.update(task_id=task, visible=True, total=file_len)
                progress_bar.start_task(task)
            ext = ext if ext else ".zip"
            with open(f'{output_filename}{ext}', "wb") as file:
                for chunk in response.iter_content(8192):
                    file.write(chunk)
                    progress_bar.advance(task, len(chunk))
            return True
        except requests.exceptions.RequestException as e:
            print(f"Произошла ошибка при скачивании: {e}")
            progress_bar.stop_task(task)
            return False
        except Exception as e:
            if try_count == 0:
                print(f'[{output_filename}]Неожиданная ошибка: попытка скачать  {try_count + 1}')
            if not self.download(session=session, download_url=download_url, output_filename=output_filename,
                                 try_count=try_count + 1, task=task, progress_bar=progress_bar):
                if try_count == 0:
                    import traceback
                    print(f"[{output_filename}] Неожиданная ошибка: {e}")
                    traceback.print_exc()
                    progress_bar.stop_task(task)
                    return False
                return False
            elif try_count == 0:
                print(f'[{output_filename}] - успешно скачан')
                return True
            return False


class MangaChanInfoFetcher(AbstractInfoFetcher):
    def __init__(self):
        super().__init__("https://im.manga-chan.me", "https://im.manga-chan.me/engine/ajax/search.php", "Манга-Тян")
        self.__download_header = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3",
            "Connection": "keep-alive"
        }

    def find_anime(self, title_name: str) -> dict:
        soup = BeautifulSoup(requests.post(self.search_url, data={"query": title_name}).text, "html.parser")
        rez = {}
        for x in soup.find_all("a"):
            if "href" in x.attrs and x.text != "Все результаты":
                href_ = x.attrs["href"]
                rez[x.text] = f"{self.base_url}/download/{href_[href_.rfind('/') + 1:]}"

        return rez

    def get_download_session(self):
        return requests.Session()

    def get_download_links(self, title_url: str) -> dict:
        chapter_urls = f'{self.base_url}/download{title_url[title_url.rfind("/"):]}'

        soap = BeautifulSoup(requests.get(chapter_urls).text, "html.parser")
        table = soap.find("table", {"id": "download_table"})
        a_ = table.find_all("a")
        i = 1
        p = 10
        link_len = len(a_)
        while p < link_len:
            i += 1
            p = p * 10

        download_url_format = "https://dl.manga-chan.me/engine/download.php?id="
        rez = []
        for j, row in enumerate(a_):
            href_ = row.attrs["href"]
            id_index = href_.rfind("=") + 1
            if id_index > 0:
                rez.insert(0, f'{download_url_format}{int(href_[id_index:])}')
        print(f'Найдено глав: {len(rez)}')
        return {'links': rez}

    def get_download_header(self, download_url: str) -> dict:
        return clone_and_update_header(header=self.__download_header,
                                       update_data={"Referer": self.base_url,
                                                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"})

    def get_download_response_and_file_ext(self, session: requests.Session,
                                           download_url: str | (str, list[str])) -> tuple:
        try:
            header = self.get_download_header(download_url)
            response = session.get(download_url, headers=header, stream=True,
                                   allow_redirects=True, timeout=30000)
            if response.status_code == 200:
                content_disposition = response.headers.get('Content-Disposition')
                if content_disposition and 'filename=' in content_disposition:
                    match = re.search(r'filename[=;"\']+([^"\']+)', content_disposition)
                    if match:
                        output_filename = match.group(1)
                        return response, output_filename[output_filename.rfind('.'):]
                return response, None
            elif response.status_code == 302 or response.status_code == 301:
                print(f"Редирект на: {response.headers.get('Location')}")
                # Если редирект, то следуем по нему вручную
                new_url = response.headers.get('Location')
                if new_url:
                    response2 = session.get(new_url, headers=header, stream=True, timeout=30000)

                    content_disposition = response2.headers.get('Content-Disposition')
                    if content_disposition and 'filename=' in content_disposition:
                        match = re.search(r'filename[=;"\']+([^"\']+)', content_disposition)
                        if match:
                            output_filename = match.group(1)
                            return response2, output_filename[output_filename.rfind('.'):]
                    return response2, None
                return None, None
            return None, None
        except requests.exceptions.RequestException as e:
            print(f"Произошла ошибка при скачивании: {e}")
            return None, None
        except Exception as e:
            print(f"Неожиданная ошибка: {e}")
            import traceback
            traceback.print_exc()
            return None, None


class ComXLifeInfoFetcher(AbstractInfoFetcher):

    def __init__(self):
        base_url = "https://com-x.life/"
        super().__init__(base_url, f"{base_url}search/", "com-x.life")
        self.__header = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36",
            "Referer": f"{self.base_url}/main",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3",
            "Connection": "keep-alive",
        }
        self.__session_not_browser = self.__create_session_test()
        self.__pre_init()

    def __del__(self):
        not_browser = self.__session_not_browser
        if not_browser:
            try:
                not_browser.close()
            except Exception as e:
                print(f"Что-то пошло не так при завершении сессии: {e}")

    def __pre_init(self):
        try:
            get = self.session_not_browser.get(f'{self.search_url}/Naruto')
            if get.status_code == 200 or (get.status_code == 400 and get.history[0].status_code == 302):
                pass
            else:
                print("Что-то тут не так...")
            return None
        except Exception as e:
            print(f"Ошибка инициализации: {e}")
            return None

    def __create_session(self):
        if not fucked_up_security.has_auth():
            print(f"Укажите ваши учётные данные")
            fucked_up_security.auth_async(self.base_url)

    def __create_session_test(self):
        try:
            session = requests.Session()
            session.headers = self.__header
            __fill_cookies__(session)
            session.get(f"{self.base_url}/main")
            return session
        except requests.exceptions.RequestException as e:
            print(f"Произошла ошибка при скачивании: {e}")
        except Exception as e:
            print(f"Неожиданная ошибка: {e}")
            import traceback
            traceback.print_exc()

    @property
    def session_not_browser(self) -> requests.Session:
        return self.__session_not_browser

    def find_anime(self, title_name: str) -> dict:
        html = self.session_not_browser.get(f'{self.search_url}{title_name}', timeout=3000).text
        print()
        soup = BeautifulSoup(html, "html.parser")
        col_main = soup.find("main", attrs={"class": "col-main"})
        rez = {}

        for x in col_main.find_all("h3"):
            rez[x.text] = x.find("a").attrs["href"]
        return rez

    def get_chapters_list(self, manga_url) -> (str, str):
        clean_url = manga_url.split('#')[0]
        response = self.session_not_browser.get(clean_url)
        if response.status_code != 200:
            print(f"✗ Ошибка при загрузке страницы: {response.status_code}")
            if "Just a moment..." in response.text or response.status_code == 403:
                print(
                    "✗ Похоже на защиту Cloudflare или бан. Попробуйте удалить comx_cookies.json и авторизоваться заново.")
            return None, None
        soup = BeautifulSoup(response.content, 'lxml')
        script_data = None
        for script in soup.find_all('script'):
            if script.string and 'window.__DATA__' in script.string:
                script_data = script.string
                break
        if not script_data:
            print("✗ Не удалось найти данные о главах (window.__DATA__)")
            return None, None
        try:
            json_match = re.search(r'window\.__DATA__\s*=\s*({.+?});', script_data, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group(1))
                chapters = data.get('chapters', [])
                chapters.sort(key=lambda x: x.get('posi', 0))
                manga_title_raw = data.get("title", "Unknown Manga")
                manga_title = self.sanitize_filename(manga_title_raw)
                return chapters, manga_title
        except Exception as e:
            print(f"✗ Ошибка парсинга данных: {e}")
        return None, None

    @staticmethod
    def sanitize_filename(filename):
        invalid_chars = '<>:"/\\|?*'
        for char in invalid_chars:
            filename = filename.replace(char, '_')
        filename = re.sub(r'[\s_]+', ' ', filename)
        return filename.strip()

    def get_download_links(self, title_url: str) -> dict:
        chapters_list, _ = self.get_chapters_list(title_url)
        rez = {'link': []}
        for x in chapters_list:
            rez['link'].extend(x["download_link"])
        return rez

    def get_download_header(self, download_url: str) -> dict:
        return clone_and_update_header(self.__header, {
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": download_url,
            "X-Requested-With": "XMLHttpRequest",
            "Origin": self.base_url
        })

    def get_manga_id_from_url(self, url):
        match = re.search(r'/(\d+)-', url)
        if match:
            return match.group(1)
        return None

    def get_download_session(self):
        session = requests.Session()
        __fill_cookies__(session=session)
        return session

    def get_download_response_and_file_ext(self, session: requests.Session,
                                           download_url: str) -> tuple:
        header = self.get_download_header(download_url)
        api_url = f"{self.base_url}/engine/ajax/controller.php?mod=api&action=chapters/download"
        news_id, chapter_id = download_url[download_url.rfind("/") + 1:].split("-")

        payload = f"chapter_id={chapter_id}&news_id={news_id}"
        link_resp = session.post(url=api_url, headers=header, data=payload)

        if link_resp.status_code != 200:
            print(f"\r  ✗ Ошибка API: {link_resp.status_code} для [#{chapter_id}]")
            return None, None

        json_data = link_resp.json()
        raw_url = json_data.get("data")

        if not raw_url:
            print(f"\r  ✗ API не вернул ссылку для [#{chapter_id}] (error: {json_data.get('error')})")
            return None, None

        download_url = "https:" + raw_url.replace("\\/", "/")
        response = session.get(download_url, headers=header, stream=True, timeout=60)
        content_disposition = response.headers.get('Content-Disposition')
        if content_disposition and 'filename=' in content_disposition:
            match = re.search(r'filename[=;"\']+([^"\']+)', content_disposition)
            if match:
                output_filename = match.group(1)
                return response, output_filename[output_filename.rfind('.'):]
        return response, None


async def resolve_captcha(url):
    return await fucked_up_security.open_page(url)


class NewComXLifeInfoFetcher(ComXLifeInfoFetcher):

    def __init__(self):
        super().__init__()
        try:
            self.__user_hash = NewComXLifeInfoFetcher.__extract_user_hash__(self)
        except ValueError:
            asyncio.run(fucked_up_security.auth_async(self.base_url))

        print()

    @staticmethod
    def __extract_user_hash__(self) -> str:
        get = self.session_not_browser.get(self.base_url)
        text = get.text
        start_ind = text.index("'", text.index('var dle_login_hash'))
        return text[start_ind + 1:text.index(";", start_ind) - 1]

    # todo: убрать
    def test_download_links(self, title_url: str, chapter_count: int):
        chapter_list, title_name = self.get_chapters_list(title_url)
        last_slash_ind = title_url.rfind('/')
        news_id = int(title_url[last_slash_ind + 1: title_url.index('-', last_slash_ind)])

        based_payload = [
            ('user_hash', self.__user_hash),
            ('news_id', news_id)
        ]
        max_chapter_in_query = chapter_count  # хуйня, которая зашита у них на сервере
        parted_chapters = []
        parted_posis = []
        posis = []
        buf = []
        for x in chapter_list:
            buf.append(x['id'])
            posis.append(x['posi'])
            if len(buf) == max_chapter_in_query:
                parted_chapters.append(buf.copy())
                parted_posis.append(posis.copy())
                buf.clear()
                posis.clear()

        if len(buf) > 0:
            parted_chapters.append(buf.copy())
            parted_posis.append(posis.copy())
            buf.clear()
            posis.clear()

        return (len(chapter_list), self.__fetch_part(title_url, parted_chapters[0], parted_posis[0], based_payload))

    def get_download_links(self, title_url: str) -> dict:
        total, lst = self.test_download_links(title_url, 30)
        rez = {'pos': [], 'ch_id': [], 'links': [], 'total': total}

        for pos, ch_id, links in lst:
            rez['pos'].append(pos)
            rez['ch_id'].append(ch_id)
            rez['links'].append(links)
        return rez

        chapter_list, title_name = self.get_chapters_list(title_url)
        last_slash_ind = title_url.rfind('/')
        news_id = int(title_url[last_slash_ind + 1: title_url.index('-', last_slash_ind)])

        # list_ = {'user_hash': self.__user_hash, 'news_id': news_id,
        #          'chapter_ids[]': [str(x['id']) for x in chapter_list]}

        based_payload = [
            ('user_hash', self.__user_hash),
            ('news_id', news_id)
        ]
        max_chapter_in_query = 50  # хуйня, которая зашита у них на сервере
        parted_chapters = []
        buf = []
        for x in chapter_list:
            buf.append(x['id'])
            if len(buf) == max_chapter_in_query:
                parted_chapters.append(buf.copy())
                buf.clear()

        if len(buf) > 0:
            parted_chapters.append(buf.copy())
            buf.clear()

        rez = []
        for part in parted_chapters:
            list_ = based_payload.copy()
            list_.extend([('chapter_ids[]', str(x)) for x in part])
            post = self.session_not_browser.post(
                url=f'{self.base_url}/engine/ajax/controller.php?mod=api&action=bulkdl/getImages',
                data=list_, headers=self.get_download_header(title_url))
            json = post.json()
            print(f'result = {json}')
            if post.status_code == 200:
                if 'captcha_question' in json:
                    asyncio.run(resolve_captcha(post.url))
                data_chapters_ = json['data']['chapters']
                rez.extend([(x['chapter_id'], x['pages']) for x in data_chapters_])
                time.sleep(2)
        return rez

    def __fetch_part(self, title_url: str, part: list[str], posis_part: list[str], based_payload: list[tuple]):
        list_ = based_payload.copy()
        list_.extend([('chapter_ids[]', str(x)) for x in part])
        post = self.session_not_browser.post(
            url=f'{self.base_url}/engine/ajax/controller.php?mod=api&action=bulkdl/getImages',
            data=list_, headers=self.get_download_header(title_url))
        json = post.json()
        print(f'result = {json}')
        if post.status_code == 200:
            if 'captcha_question' in json:
                asyncio.run(resolve_captcha(post.url))
            data_chapters_ = json['data']['chapters']
            return [(pos, x['chapter_id'], x['pages']) for pos, x in zip(posis_part, data_chapters_)]
        return [()]

    def get_download_response_and_file_ext(self, session: requests.Session,
                                           download_url: str) -> tuple:

        try:
            header = self.get_download_header(download_url)
            response = session.get(download_url, headers=header, stream=True,
                                   allow_redirects=True, timeout=30000)
            if response.status_code == 200:
                content_disposition = response.headers.get('Content-Disposition')
                mimetypes.guess_extension(response.headers.get('Content-Type'))
                if content_disposition and 'filename=' in content_disposition:
                    match = re.search(r'filename[=;"\']+([^"\']+)', content_disposition)
                    if match:
                        output_filename = match.group(1)
                        return response, output_filename[output_filename.rfind('.'):]
                return response, None
            elif response.status_code == 302 or response.status_code == 301:
                print(f"Редирект на: {response.headers.get('Location')}")
                # Если редирект, то следуем по нему вручную
                new_url = response.headers.get('Location')
                if new_url:
                    response2 = session.get(new_url, headers=header, stream=True, timeout=30000)

                    content_disposition = response2.headers.get('Content-Disposition')
                    if content_disposition and 'filename=' in content_disposition:
                        match = re.search(r'filename[=;"\']+([^"\']+)', content_disposition)
                        if match:
                            output_filename = match.group(1)
                            return response2, output_filename[output_filename.rfind('.'):]
                    return response2, None
                return None, None
            return None, None
        except requests.exceptions.RequestException as e:
            print(f"Произошла ошибка при скачивании: {e}")
            return None, None
        except Exception as e:
            print(f"Неожиданная ошибка: {e}")
            import traceback
            traceback.print_exc()
            return None, None

    def download(self, session: requests.Session, download_url: str | (str, list[str]), output_filename: str,
                 progress_bar: Progress,
                 try_count=0, task: TaskID = None) -> bool:
        if try_count >= download_try_limit:
            return False
        try:
            if isinstance(download_url, str):
                response, ext = self.get_download_response_and_file_ext(session=session, download_url=download_url)
                if ext is None and 'Content-Type' in response.headers:
                    ext = mimetypes.guess_extension(response.headers.get('Content-Type'))

                with open(f'{output_filename}{ext}', 'wb') as f:
                    for chunk in response.iter_content(8192):
                        f.write(chunk)
                # todo: прописать скачку файла картинки и конвертацию его в нормальный формат
                return True
            else:
                tmp_folder = output_filename
                res_zip_name = os.path.split(tmp_folder)[1] + ".cbz"
                base_dir = os.path.split(tmp_folder)[0]
                makedirs(tmp_folder, exist_ok=True)
                urls = download_url
                urls_count = len(urls)
                if try_count == 0:
                    progress_bar.update(task_id=task, visible=True, total=urls_count)
                    progress_bar.start_task(task)
                i = util.get_max_power(size=urls_count)
                for ind, url in enumerate(urls):
                    filename = os.path.join(tmp_folder, f'{ind + 1:0{i}}')
                    if not self.download(session, url, filename, progress_bar, try_count, task):
                        print(f'Не удалось скачать файл {url}')
                        return False
                    progress_bar.advance(task, 1)

                with ZipFile(os.path.join(base_dir, res_zip_name), "w", compression=ZIP_DEFLATED) as cbz:
                    files = sorted(os.listdir(tmp_folder))
                    for file in files:
                        if file.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
                            full_path = os.path.join(tmp_folder, file)
                            cbz.write(full_path, arcname=file)
                import shutil
                shutil.rmtree(tmp_folder)
                return True
        except requests.exceptions.RequestException as e:
            print(f"Произошла ошибка при скачивании: {e}")
            progress_bar.stop_task(task)
            return False
        except Exception as e:
            if try_count == 0:
                print(f'[{output_filename}]Неожиданная ошибка: попытка скачать  {try_count + 1}')
            if not self.download(session=session, download_url=download_url, output_filename=output_filename,
                                 try_count=try_count + 1, task=task, progress_bar=progress_bar):
                if try_count == 0:
                    import traceback
                    print(f"[{output_filename}] Неожиданная ошибка: {e}")
                    traceback.print_exc()
                    progress_bar.stop_task(task)
                    return False
            return False

        #     file_len = int(response.headers["Content-Length"])
        #     if try_count == 0:
        #         progress_bar.update(task_id=task, visible=True, total=file_len)
        #         progress_bar.start_task(task)
        #     ext = ext if ext else ".zip"
        #     with open(f'{output_filename}{ext}', "wb") as file:
        #         for chunk in response.iter_content(8192):
        #             file.write(chunk)
        #             progress_bar.advance(task, len(chunk))
        #     return True
        # except requests.exceptions.RequestException as e:
        #     print(f"Произошла ошибка при скачивании: {e}")
        #     progress_bar.stop_task(task)
        #     return False
        # except Exception as e:
        #     if try_count == 0:
        #         print(f'[{output_filename}]Неожиданная ошибка: попытка скачать  {try_count + 1}')
        #     if not self.download(session=session, download_url=download_url, output_filename=output_filename,
        #                          try_count=try_count + 1, task=task, progress_bar=progress_bar):
        #         if try_count == 0:
        #             import traceback
        #             print(f"[{output_filename}] Неожиданная ошибка: {e}")
        #             traceback.print_exc()
        #             progress_bar.stop_task(task)
        #             return False
        #         return False
        #     elif try_count == 0:
        #         print(f'[{output_filename}] - успешно скачан')
        #         return True
        #     return False


def add_cookies_to_session(session, cookies_data):
    """
    Добавляет куки из словаря в requests.Session

    Args:
        session: requests.Session объект
        cookies_data: список кук в формате, который вы предоставили
    """
    for cookie in cookies_data:
        session.cookies.set(
            name=cookie['name'],
            value=cookie['value'],
            domain=cookie.get('domain'),
            path=cookie.get('path', '/'),
            secure=cookie.get('secure', False),
            rest={'HttpOnly': cookie.get('httpOnly', False)}  # Для совместимости
        )

    return session


def __auth__():
    print("Необходима авторизация")
    try:
        asyncio.run(fucked_up_security.auth_async('https://com-x.life'))
        os.system('cls' if os.name == 'nt' else 'clear')
    except BaseException as ignore:
        pass


def __fill_cookies__(session: requests.Session):
    if auth_cookie:
        add_cookies_to_session(session, auth_cookie)
        print()
    else:
        __auth__()
        __fill_cookies__(session)
