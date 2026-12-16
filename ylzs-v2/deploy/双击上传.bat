@echo off
title 上传银龄智声安装包
if not exist "D:\ylzs-v2\deploy\_sshhome" mkdir "D:\ylzs-v2\deploy\_sshhome"
set HOME=D:\ylzs-v2\deploy\_sshhome
echo.
echo ==== 正在把安装包传到服务器 ====
echo      稍后会提示输密码。输密码时屏幕上什么都不显示，这是正常的，
echo      输完直接按回车就行。
echo.
"D:\关于电脑\Git\usr\bin\scp.exe" -o StrictHostKeyChecking=accept-new "D:\ylzs-v2\deploy\ylzs-pkg.tar.gz" "D:\ylzs-v2\deploy\deploy.sh" root@YOUR_SERVER_HOST:/opt/
if errorlevel 1 goto fail
echo.
echo ==== 上传完成：两个文件都传上去了 ====
echo      接下来回到服务器那个窗口，敲：  ls -l /opt/ylzs-pkg.tar.gz
echo      应看到 902649 字节、时间是今天刚传的
goto end
:fail
echo.
echo ==== 上传失败：请把上面那行英文报错截图给我 ====
echo      若是 Permission denied，就是密码打错了，重新双击本文件
echo      若是 Could not resolve hostname，是网络断了，等一会儿再试
:end
echo.
pause
