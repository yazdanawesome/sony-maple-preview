sudo ~/tools/flipcount 22 > /tmp/fc.txt &
sleep 0.5
for i in 1 2; do
 sudo python3 ~/tools/touch.py swipe 1 960 900 960 500
 sudo python3 ~/tools/touch.py swipe 600 1500 600 400 250
 sudo python3 ~/tools/touch.py swipe 600 400 600 1500 250
 sudo python3 ~/tools/touch.py swipe 1078 960 100 960 400
done
wait; cat /tmp/fc.txt
